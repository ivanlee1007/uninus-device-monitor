"""Native advanced-history/export wire tests (M5-B5): real Core/Auth/Store.

Administrator-only WebSocket queries and reproducible exports over the three
shipped ledgers. Never connects to a live installation; no .222/.223 access.
"""

import hashlib
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import test_card_operations_bridge as bridge
import test_operations_runtime as core
from test_runtime import rule

from custom_components.uninus_device_monitor.const import DOMAIN

ADMIN_ID_FIELDS = {
    "schema_version", "available", "error", "filters", "records", "next_cursor", "total_matched",
}
EXPORT_ID_FIELDS = {
    "schema_version", "available", "error", "format", "filename", "content", "encoding",
    "sha256", "byte_length", "record_count", "filters",
}
ERROR_DOMAIN = {
    "not_loaded", "storage_invalid", "storage_unavailable", "source_unavailable",
    "clock_invalid", "maintenance_unavailable", "stopped", "unloading",
}


class HistoryNativeTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = core.OperationsCoreTests.asyncSetUp
    asyncTearDown = bridge.CardOperationsBridgeTests.asyncTearDown
    setup_boundary = core.OperationsCoreTests.setup_boundary
    setup_runtime = core.OperationsCoreTests.setup_runtime
    active_alert = core.OperationsCoreTests.active_alert
    acknowledge = core.OperationsCoreTests.acknowledge
    connect = core.OperationsCoreTests.connect
    request = core.OperationsCoreTests.request

    async def seed(self):
        """One resolved alert + one acknowledgement + one paused rule + expiry."""
        await self.setup_boundary()
        await self.setup_runtime()
        alert_id = await self.active_alert()
        # Acknowledge while the incident is still active, then resolve it.
        await self.acknowledge(
            {"alert_id": alert_id, "expected_revision": 0, "request_id": "a" * 32},
            user_id=self.admin.id,
        )
        self.hass.states.async_set("sensor.framework_temperature", "30")
        await self.hass.async_block_till_done()
        policy = self.hass.data[DOMAIN]["rule_notifications_engine"]
        await policy.async_set_suppression(
            scope="rule",
            target_id=rule()["id"],
            duration_seconds=3600,
            expected_revision=0,
            request_id="b" * 32,
            actor_user_id=self.admin.id,
        )
        return alert_id

    async def ws(self, connection, output, msg_id, type_, **payload):
        return await self.request(
            connection, output, {"id": msg_id, "type": f"{DOMAIN}/{type_}", **payload}
        )

    async def test_history_and_export_are_admin_only_before_any_lookup(self):
        from homeassistant.auth.const import GROUP_ID_ADMIN

        await self.setup_boundary()
        await self.setup_runtime()
        viewer = await self.hass.auth.async_create_user("History viewer")
        inactive = await self.hass.auth.async_create_user(
            "Disabled history admin", group_ids=[GROUP_ID_ADMIN]
        )
        await self.hass.auth.async_deactivate_user(inactive)
        system = await self.hass.auth.async_create_system_user(
            "System history admin", group_ids=[GROUP_ID_ADMIN]
        )
        connection, output = self.connect(viewer)
        denied_viewer = await self.ws(connection, output, 1, "history")
        self.assertEqual({"id", "type", "success", "error"}, set(denied_viewer))
        self.assertEqual("unauthorized", denied_viewer["error"]["code"])
        self.assertEqual("Administrator required", denied_viewer["error"]["message"])
        self.assertNotIn("result", denied_viewer)
        denied_export = await self.ws(connection, output, 2, "export", format="json")
        self.assertEqual("unauthorized", denied_export["error"]["code"])

        class NoLookup(dict):
            def get(self, *args):
                raise AssertionError("Denied identity reached runtime lookup")

            def __getitem__(self, key):
                raise AssertionError("Denied identity reached runtime lookup")

        for user in (inactive, system, viewer):
            denied_connection, denied_output = self.connect(user)
            with self.subTest(user=user.name), patch.dict(
                self.hass.data, {DOMAIN: NoLookup()}
            ):
                denied = await self.ws(denied_connection, denied_output, 3, "history")
            self.assertEqual("unauthorized", denied["error"]["code"])
            self.assertNotIn("result", denied)

    async def test_absent_engines_are_not_loaded_not_empty_success(self):
        await self.setup_boundary()
        connection, output = self.connect(self.admin)
        absent = await self.ws(connection, output, 1, "history")
        self.assertTrue(absent["success"], absent)
        self.assertEqual(ADMIN_ID_FIELDS, set(absent["result"]))
        self.assertEqual(
            {
                "schema_version": 1,
                "available": False,
                "error": "not_loaded",
                "filters": {"start": None, "end": None, "rule_id": None, "scope": None},
                "records": [],
                "next_cursor": None,
                "total_matched": 0,
            },
            absent["result"],
        )
        missing_export = await self.ws(connection, output, 2, "export", format="csv")
        self.assertTrue(missing_export["success"], missing_export)
        self.assertEqual(EXPORT_ID_FIELDS, set(missing_export["result"]))
        self.assertEqual(
            {
                "schema_version": 1,
                "available": False,
                "error": "not_loaded",
                "format": "csv",
                "filename": None,
                "content": "",
                "encoding": "utf-8",
                "sha256": None,
                "byte_length": 0,
                "record_count": 0,
                "filters": {"start": None, "end": None, "rule_id": None, "scope": None},
            },
            missing_export["result"],
        )

    async def test_query_returns_three_kinds_and_filters_exactly(self):
        alert_id = await self.seed()
        connection, output = self.connect(self.admin)
        policy = self.hass.data[DOMAIN]["rule_notifications_engine"]
        source = self.entry.runtime_data.engine
        alert = next(a for a in source.document["alerts"] if a["id"] == alert_id)
        result = await self.ws(connection, output, 1, "history", limit=100)
        self.assertTrue(result["success"], result)
        payload = result["result"]
        self.assertEqual(ADMIN_ID_FIELDS, set(payload))
        self.assertTrue(payload["available"])
        self.assertIsNone(payload["error"])
        kinds = [record["kind"] for record in payload["records"]]
        self.assertIn("alert", kinds)
        self.assertIn("acknowledge", kinds)
        self.assertIn("policy", kinds)
        self.assertEqual(payload["total_matched"], len(payload["records"]))
        self.assertIsNone(payload["next_cursor"])
        # Exact filter echo.
        self.assertEqual(
            {"start": None, "end": None, "rule_id": None, "scope": None}, payload["filters"]
        )
        # Time window covering everything includes every record; a window
        # after the last record excludes all (inclusive boundaries pinned
        # in the pure suite; native pins the wired filter path).
        last_time = max(
            record.get("opened_at") or record["occurred_at"] for record in payload["records"]
        )
        from datetime import datetime, timedelta

        after = (datetime.fromisoformat(last_time) + timedelta(microseconds=1)).isoformat()
        empty = await self.ws(connection, output, 2, "history", start=after)
        self.assertEqual([], empty["result"]["records"])
        self.assertEqual(0, empty["result"]["total_matched"])
        # Rule filter keeps only records linked to the seeded rule.
        by_rule = await self.ws(connection, output, 3, "history", rule_id=rule()["id"])
        self.assertGreater(len(by_rule["result"]["records"]), 0)
        for record in by_rule["result"]["records"]:
            if record["kind"] == "alert":
                self.assertEqual(rule()["id"], record["rule_id"])
            elif record["kind"] == "acknowledge":
                linked = next(
                    a for a in source.document["alerts"] if a["id"] == record["alert_id"]
                )
                self.assertEqual(rule()["id"], linked["rule_id"])
            else:
                self.assertEqual("rule", record["target"]["scope"])
                self.assertEqual(rule()["id"], record["target"]["target_id"])
        # Scope filter returns only policy records of that scope.
        by_scope = await self.ws(connection, output, 4, "history", scope="rule")
        self.assertGreater(len(by_scope["result"]["records"]), 0)
        self.assertTrue(
            all(
                record["kind"] == "policy" and record["target"]["scope"] == "rule"
                for record in by_scope["result"]["records"]
            )
        )
        # Domain violations on declared keys fail closed with validation_error.
        msg_id = 5
        for bad in (
            {"limit": 0},
            {"limit": 501},
            {"limit": True},
            {"scope": "entity"},
            {"rule_id": "Bad Rule"},
            {"start": "not-a-time"},
            {"cursor": "garbage"},
        ):
            msg_id += 1
            denied = await self.ws(connection, output, msg_id, "history", **bad)
            self.assertFalse(denied["success"], denied)
            self.assertEqual("validation_error", denied["error"]["code"])
            self.assertNotIn("result", denied)
        # Unknown keys and a missing required format are the framework's
        # strict-schema rejections (official HA contract), before any handler.
        msg_id += 1
        unknown = await self.ws(connection, output, msg_id, "history", unexpected=1)
        self.assertEqual("invalid_format", unknown["error"]["code"])
        self.assertNotIn("result", unknown)
        msg_id += 1
        bad_export = await self.ws(connection, output, msg_id, "export", format="xml")
        self.assertEqual("validation_error", bad_export["error"]["code"])
        msg_id += 1
        missing_format = await self.ws(connection, output, msg_id, "export")
        self.assertEqual("invalid_format", missing_format["error"]["code"])

    async def test_pagination_walks_every_record_exactly_once_natively(self):
        await self.seed()
        connection, output = self.connect(self.admin)
        first = await self.ws(connection, output, 1, "history", limit=2)
        self.assertTrue(first["success"], first)
        total = first["result"]["total_matched"]
        self.assertGreater(total, 2)
        walked, cursor, msg_id = [], first["result"]["next_cursor"], 2
        walked.extend(first["result"]["records"])
        while cursor is not None:
            page = await self.ws(connection, output, msg_id, "history", limit=2, cursor=cursor)
            msg_id += 1
            self.assertTrue(page["success"], page)
            self.assertEqual(total, page["result"]["total_matched"])
            walked.extend(page["result"]["records"])
            cursor = page["result"]["next_cursor"]
        self.assertEqual(total, len(walked))
        keys = [
            (
                record.get("opened_at") or record["occurred_at"],
                {"alert": 0, "acknowledge": 1, "policy": 2}[record["kind"]],
                record.get("id") or record.get("request_id") or str(record["revision"]),
            )
            for record in walked
        ]
        self.assertEqual(sorted(keys), keys, "native timeline must be totally ordered")
        self.assertEqual(len(set(keys)), len(keys), "native pagination duplicated a record")

    async def test_export_bytes_are_reproducible_and_hash_verified(self):
        await self.seed()
        connection, output = self.connect(self.admin)
        msg_id = 0
        for fmt in ("json", "csv"):
            msg_id += 1
            first = await self.ws(connection, output, msg_id, "export", format=fmt)
            self.assertTrue(first["success"], first)
            payload = first["result"]
            self.assertEqual(EXPORT_ID_FIELDS, set(payload))
            self.assertTrue(payload["available"])
            self.assertIsNone(payload["error"])
            self.assertEqual(fmt, payload["format"])
            self.assertEqual("utf-8", payload["encoding"])
            self.assertEqual(f"uninus-history-export.{fmt}", payload["filename"])
            content = payload["content"].encode("utf-8")
            self.assertEqual(len(content), payload["byte_length"])
            self.assertEqual(hashlib.sha256(content).hexdigest(), payload["sha256"])
            self.assertRegex(payload["sha256"], r"^[a-f0-9]{64}$")
            # Reproducibility: a second export of the same ledger state is
            # byte-identical, and the audit chain is present in both formats.
            msg_id += 1
            again = await self.ws(connection, output, msg_id, "export", format=fmt)
            self.assertEqual(payload["sha256"], again["result"]["sha256"])
            self.assertEqual(payload["content"], again["result"]["content"])
            if fmt == "json":
                parsed = json.loads(payload["content"])
                self.assertEqual(1, parsed["schema_version"])
                self.assertEqual(payload["record_count"], parsed["export"]["record_count"])
                kinds = {record["kind"] for record in parsed["export"]["records"]}
                self.assertEqual({"alert", "acknowledge", "policy"}, kinds)
            else:
                lines = payload["content"].split("\n")
                self.assertEqual("", lines[-1])
                self.assertEqual(payload["record_count"] + 1, len([x for x in lines if x]))
                self.assertEqual(25, len(lines[0].split(",")))
        # Filters echo into the export and change the bytes deterministically.
        msg_id += 1
        filtered = await self.ws(connection, output, msg_id, "export", format="json", scope="rule")
        self.assertEqual(
            {"start": None, "end": None, "rule_id": None, "scope": "rule"},
            filtered["result"]["filters"],
        )
        parsed = json.loads(filtered["result"]["content"])
        self.assertTrue(
            all(record["target"]["scope"] == "rule" for record in parsed["export"]["records"])
        )
        self.assertNotEqual(payload["sha256"], filtered["result"]["sha256"])

    async def test_export_survives_reload_with_identical_sha256(self):
        alert_id = await self.seed()
        connection, output = self.connect(self.admin)
        before = await self.ws(connection, output, 1, "export", format="json")
        # Reload both ledgers from durable storage; the same filtered records
        # must render identical bytes (reproducibility across process state).
        self.assertTrue(await core.async_unload_entry(self.hass, self.entry))
        await self.setup_runtime()
        after = await self.ws(connection, output, 2, "export", format="json")
        self.assertEqual(before["result"]["sha256"], after["result"]["sha256"])
        self.assertEqual(before["result"]["content"], after["result"]["content"])
        durable = json.loads(Path(self.hass.data[DOMAIN]["operations_engine"].store.store.path
                                ).read_text(encoding="utf-8"))
        self.assertEqual(1, len(durable["data"]["audit"]))

    async def test_unavailable_ledger_fails_closed_without_partial_export(self):
        await self.seed()
        connection, output = self.connect(self.admin)
        operations = self.hass.data[DOMAIN]["operations_engine"]
        operations.available = False
        operations.error = "storage_unavailable"
        history_result = await self.ws(connection, output, 1, "history")
        self.assertTrue(history_result["success"], history_result)
        self.assertFalse(history_result["result"]["available"])
        self.assertEqual("storage_unavailable", history_result["result"]["error"])
        self.assertEqual([], history_result["result"]["records"])
        export_result = await self.ws(connection, output, 2, "export", format="json")
        self.assertTrue(export_result["success"], export_result)
        self.assertFalse(export_result["result"]["available"])
        self.assertEqual("", export_result["result"]["content"])
        self.assertIsNone(export_result["result"]["sha256"])
        self.assertEqual(0, export_result["result"]["byte_length"])
        self.assertEqual(0, export_result["result"]["record_count"])

    async def test_internal_errors_are_sanitized(self):
        await self.seed()
        connection, output = self.connect(self.admin)
        with patch(
            "custom_components.uninus_device_monitor.history_ha.query_history",
            side_effect=RuntimeError("private disk path"),
        ):
            failed = await self.ws(connection, output, 1, "history")
        self.assertEqual("internal_error", failed["error"]["code"])
        self.assertNotIn("private", str(failed))

    async def test_wall_clock_filters_use_exact_ledger_timestamps(self):
        # Float-safe wiring check: filtering at the exact opened_at string of
        # a durable record includes it (inclusive start) and one microsecond
        # later excludes it — parsed datetimes, never float deltas.
        alert_id = await self.seed()
        source = self.entry.runtime_data.engine
        opened = next(a for a in source.document["alerts"] if a["id"] == alert_id)["opened_at"]
        connection, output = self.connect(self.admin)
        included = await self.ws(connection, output, 1, "history", start=opened, rule_id=rule()["id"])
        self.assertTrue(included["success"], included)
        self.assertGreaterEqual(included["result"]["total_matched"], 1)
        from datetime import datetime, timedelta

        later = (datetime.fromisoformat(opened) + timedelta(microseconds=1)).isoformat()
        excluded = await self.ws(connection, output, 2, "history", start=later, rule_id=rule()["id"])
        kinds = [record["kind"] for record in excluded["result"]["records"]]
        self.assertNotIn("alert", kinds)


if __name__ == "__main__":
    unittest.main()