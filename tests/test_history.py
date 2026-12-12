"""Pure advanced-history/export contract tests (M5-B5).

Three durable ledgers feed one deterministic timeline: alerting records,
acknowledgement audit rows and policy audit rows. Filters (time range, rule,
scope) compose with AND; pagination is a float-safe keyset (no boundary-exact
float delta is ever compared against a >= gate — M6_RELEASE flake lesson);
export bytes are reproducible and hashed with sha256.
"""

import hashlib
import json
import unittest
from copy import deepcopy
from datetime import datetime, timedelta

from pure_module_loader import load_pure_module

alerting = load_pure_module("alerting")
history = load_pure_module("history")

ValidationError = alerting.ValidationError

BASE = 1797096197.0
T0 = alerting.timestamp(BASE)
FILTERS = {"start": None, "end": None, "rule_id": None, "scope": None}


def alert_row(index, *, rule_id="rule-a", status="resolved", reason="recovered", at=None):
    when = at if at is not None else alerting.timestamp(BASE + index)
    return {
        "id": "%032x" % index,
        "rule_id": rule_id,
        "entity_id": "sensor.framework_temperature",
        "name": "Isolated fixture %d" % index,
        "severity": "warning",
        "status": status,
        "opened_at": when,
        "updated_at": when,
        "resolved_at": when if status == "resolved" else None,
        "value": 36.0 + index,
        "reason": reason,
        "action_status": "none",
    }


def ack_row(index, *, alert_id="%032x" % 0, at=None):
    return {
        "request_id": "%032x" % (0xB00 + index),
        "alert_id": alert_id,
        "actor_user_id": "%032x" % 0xA11,
        "action": "acknowledge",
        "expected_revision": index,
        "revision": index + 1,
        "occurred_at": at if at is not None else alerting.timestamp(BASE + 10 + index),
        "outcome": "acknowledged",
    }


def policy_row(index, *, scope="rule", target_id="rule-a", action="set_suppression",
               parameters=None, actor="human", at=None):
    return {
        "request_id": None if actor == "system" else "%032x" % (0xC00 + index),
        "actor_kind": actor,
        "actor_user_id": None if actor == "system" else "%032x" % 0xA11,
        "action": action,
        "target": {"scope": scope, "target_id": target_id},
        "parameters": parameters if parameters is not None else {"duration_seconds": 3600},
        "expected_revision": index,
        "revision": index + 1,
        "occurred_at": at if at is not None else alerting.timestamp(BASE + 20 + index),
        "outcome": "set" if action == "set_suppression" else "expired",
    }


def documents(alerts=(), acks=(), policies=()):
    return (
        {"schema_version": 2, "revision": 1, "alerts": list(alerts)},
        {"schema_version": 1, "revision": len(acks), "audit": list(acks)},
        {"schema_version": 1, "revision": len(policies), "audit": list(policies)},
    )


def ident(record):
    if record["kind"] == "alert":
        return "alert:" + record["id"]
    if record["kind"] == "acknowledge":
        return "acknowledge:" + record["request_id"]
    return "policy:" + (record["request_id"] or "sys:%016d" % record["revision"])


def walk(docs, limit, **filters):
    """Page through the whole result; return the concatenated record list."""
    walked, cursor, guard = [], None, 0
    while True:
        guard += 1
        assert guard <= 2000, "cursor loop must terminate"
        page = history.query_history(*docs, history.validate_query(
            {"limit": limit, "cursor": cursor, **filters}))
        walked.extend(page["records"])
        cursor = page["next_cursor"]
        if cursor is None:
            return walked


class HistoryQueryTests(unittest.TestCase):
    def test_all_three_kinds_project_with_exact_keys_and_total_order(self):
        docs = documents(
            alerts=[alert_row(0), alert_row(1, rule_id="rule-b")],
            acks=[ack_row(0)],
            policies=[policy_row(0),
                      policy_row(1, actor="system", action="expire_suppression",
                                 parameters={"policy_id": "p" * 32, "expires_at": T0})],
        )
        records = history.query_history(*docs, history.validate_query({}))["records"]
        self.assertEqual(["alert", "alert", "acknowledge", "policy", "policy"],
                         [record["kind"] for record in records])
        self.assertEqual(
            {"kind", "id", "rule_id", "entity_id", "name", "severity", "status",
             "opened_at", "updated_at", "resolved_at", "value", "reason", "action_status"},
            set(records[0]),
        )
        self.assertEqual(
            {"kind", "request_id", "alert_id", "actor_user_id", "action",
             "expected_revision", "revision", "occurred_at", "outcome"},
            set(records[2]),
        )
        self.assertEqual(
            {"kind", "request_id", "actor_kind", "actor_user_id", "action", "target",
             "parameters", "expected_revision", "revision", "occurred_at", "outcome"},
            set(records[3]),
        )
        # Whitelist discipline: alerting-only extras never leak into the projection.
        self.assertNotIn("recovery_action_status", records[0])

    def test_time_filter_is_inclusive_at_both_boundaries(self):
        docs = documents(alerts=[alert_row(index) for index in range(5)])
        first, last = alert_row(0)["opened_at"], alert_row(4)["opened_at"]
        matched = history.query_history(*docs, history.validate_query(
            {"start": first, "end": last}))
        self.assertEqual(5, matched["total_matched"])
        # One microsecond outside either boundary drops exactly the edge records.
        after_first = history.query_history(*docs, history.validate_query(
            {"start": _shift(first, 1)}))
        self.assertEqual(4, after_first["total_matched"])
        before_last = history.query_history(*docs, history.validate_query(
            {"end": _shift(last, -1)}))
        self.assertEqual(4, before_last["total_matched"])
        empty = history.query_history(*docs, history.validate_query(
            {"start": _shift(last, 1_000_000)}))
        self.assertEqual([], empty["records"])
        self.assertEqual(0, empty["total_matched"])
        self.assertIsNone(empty["next_cursor"])

    def test_rule_filter_links_acks_and_incident_policies_and_drops_pruned(self):
        a0, a1 = alert_row(0), alert_row(1, rule_id="rule-b")
        docs = documents(
            alerts=[a0, a1],
            acks=[ack_row(0, alert_id=a0["id"]), ack_row(1, alert_id=a1["id"])],
            policies=[policy_row(0, scope="rule", target_id="rule-a"),
                      policy_row(1, scope="incident", target_id=a1["id"]),
                      policy_row(2, scope="device", target_id="d" * 32)],
        )
        matched = history.query_history(*docs, history.validate_query(
            {"rule_id": "rule-a"}))["records"]
        self.assertEqual(
            ["alert:" + a0["id"], "acknowledge:" + ack_row(0)["request_id"],
             "policy:" + policy_row(0)["request_id"]],
            [ident(record) for record in matched],
        )
        # A pruned alert (evicted from the ledger) cannot be linked to a rule.
        pruned = documents(
            alerts=[],
            acks=[ack_row(0, alert_id=a0["id"])],
            policies=[policy_row(1, scope="incident", target_id=a1["id"])],
        )
        self.assertEqual([], history.query_history(*pruned, history.validate_query(
            {"rule_id": "rule-a"}))["records"])
        self.assertEqual([], history.query_history(*pruned, history.validate_query(
            {"rule_id": "rule-b"}))["records"])

    def test_scope_filter_returns_only_matching_policy_records(self):
        docs = documents(
            alerts=[alert_row(0)],
            acks=[ack_row(0)],
            policies=[policy_row(0, scope="device", target_id="d" * 32),
                      policy_row(1, scope="incident", target_id="%032x" % 0)],
        )
        matched = history.query_history(*docs, history.validate_query(
            {"scope": "device"}))["records"]
        self.assertEqual(["policy:" + policy_row(0)["request_id"]],
                         [ident(record) for record in matched])
        self.assertTrue(all(record["target"]["scope"] == "device" for record in matched))
        incident = history.query_history(*docs, history.validate_query(
            {"scope": "incident"}))["records"]
        self.assertEqual(["policy:" + policy_row(1)["request_id"]],
                         [ident(record) for record in incident])

    def test_filters_compose_with_and(self):
        docs = documents(
            alerts=[alert_row(0), alert_row(1, rule_id="rule-b")],
            policies=[policy_row(0, scope="rule", target_id="rule-a"),
                      policy_row(1, scope="rule", target_id="rule-b")],
        )
        matched = history.query_history(*docs, history.validate_query(
            {"rule_id": "rule-a", "scope": "rule"}))["records"]
        self.assertEqual(["policy:" + policy_row(0)["request_id"]],
                         [ident(record) for record in matched])

    def test_pagination_walks_every_record_exactly_once(self):
        docs = documents(
            alerts=[alert_row(index) for index in range(17)],
            acks=[ack_row(index) for index in range(9)],
            policies=[policy_row(index) for index in range(11)],
        )
        full = history.query_history(*docs, history.validate_query({}))
        self.assertEqual(37, full["total_matched"])
        self.assertIsNone(full["next_cursor"])
        for limit in (1, 2, 7, 36, 37, 38, 500):
            walked = walk(docs, limit)
            self.assertEqual([ident(record) for record in full["records"]],
                             [ident(record) for record in walked],
                             "page size %d lost or duplicated records" % limit)

    def test_identical_timestamps_are_totally_ordered_and_never_skipped(self):
        same = alerting.timestamp(BASE + 300)
        docs = documents(
            alerts=[alert_row(index, at=same) for index in range(6)],
            acks=[ack_row(index, at=same) for index in range(4)],
            policies=[policy_row(index, actor="system", action="expire_suppression",
                                 parameters={"policy_id": "%032x" % index,
                                             "expires_at": same}, at=same)
                      for index in range(4)],
        )
        full = history.query_history(*docs, history.validate_query({}))
        keys = [_key(record) for record in full["records"]]
        self.assertEqual(sorted(keys), keys)
        self.assertEqual(len(set(keys)), len(keys), "total order must be strict")
        self.assertEqual([ident(record) for record in full["records"]],
                         [ident(record) for record in walk(docs, 3)])

    def test_keyset_pagination_is_float_safe_at_flake_boundaries(self):
        # M6_RELEASE flake shape: float clock overrides where (x + d) - x can
        # round below d. A boundary-exact float delta against a >= gate silently
        # drops records; the keyset cursor compares parsed datetimes instead and
        # must keep every record across page boundaries.
        times = [alerting.timestamp(BASE + 0.1 * index) for index in range(40)]
        created = 1797096197.1
        adversarial = alert_row(100, at=alerting.timestamp(created + 300))
        docs = documents(alerts=[adversarial] +
                         [alert_row(index, at=times[index]) for index in range(40)])
        full = history.query_history(*docs, history.validate_query({}))
        self.assertEqual(41, full["total_matched"])
        for limit in (1, 3, 41):
            self.assertEqual([ident(record) for record in full["records"]],
                             [ident(record) for record in walk(docs, limit)],
                             "float-boundary page size %d lost records" % limit)
        # A record sitting exactly at the cursor boundary is served exactly once.
        page_one = history.query_history(*docs, history.validate_query({"limit": 21}))
        page_two = history.query_history(*docs, history.validate_query(
            {"limit": 20, "cursor": page_one["next_cursor"]}))
        ids_one = {ident(record) for record in page_one["records"]}
        ids_two = {ident(record) for record in page_two["records"]}
        self.assertFalse(ids_one & ids_two, "boundary record repeated across pages")
        self.assertEqual(41, len(ids_one | ids_two))

    def test_cursor_round_trip_and_tamper_evidence(self):
        token = history.encode_cursor("2026-12-13T01:23:17+00:00", 0, "%032x" % 7)
        decoded = history.decode_cursor(token)
        self.assertEqual(datetime.fromisoformat("2026-12-13T01:23:17+00:00"), decoded[0])
        self.assertEqual(0, decoded[1])
        self.assertEqual("%032x" % 7, decoded[2])
        for bad in ("", "x", "!!!!", "a" * 2049,
                    _b64([2, "2026-12-13T01:23:17+00:00", 0, "a" * 32]),
                    _b64([1, "2026-12-13T01:23:17", 0, "a" * 32]),
                    _b64([1, "2026-12-13T01:23:17+00:00+00:00", 0, "a" * 32]),
                    _b64([1, "2026-12-13T01:23:17+00:00", True, "a" * 32]),
                    _b64([1, "2026-12-13T01:23:17+00:00", 9, "a" * 32]),
                    _b64([1, "2026-12-13T01:23:17+00:00", "0", "a" * 32]),
                    _b64([1, "2026-12-13T01:23:17+00:00", 0, "not-a-token"]),
                    _b64([1, "2026-12-13T01:23:17+00:00", 0]),
                    _b64([1, "2026-12-13T01:23:17+00:00", 0, "a" * 32, "extra"])):
            with self.subTest(token=bad[:24]), self.assertRaises(ValidationError):
                history.decode_cursor(bad)
        # The system-row tie-break token form is accepted.
        system = history.decode_cursor(history.encode_cursor(
            "2026-12-13T01:23:17+00:00", 2, "sys:%016d" % 5))
        self.assertEqual("sys:%016d" % 5, system[2])

    def test_validate_query_is_strict_about_keys_and_types(self):
        good = history.validate_query({"start": T0, "end": alerting.timestamp(BASE + 10),
                                       "rule_id": "rule-a", "scope": "device",
                                       "limit": 25})
        self.assertEqual({"start": T0, "end": alerting.timestamp(BASE + 10),
                          "rule_id": "rule-a", "scope": "device"}, good["filters"])
        self.assertEqual(25, good["limit"])
        self.assertIsNone(good["cursor"])
        for source in (
            {"unexpected": 1},
            {"start": "not-a-time"},
            {"start": "2026-12-13T01:23:17"},           # naive (no offset)
            {"start": "2026-12-13T01:23:17+08:00"},     # non-UTC offset
            {"end": T0, "start": alerting.timestamp(BASE + 1)},  # start > end
            {"rule_id": "Rule A"},
            {"rule_id": "x" * 65},
            {"rule_id": 5},
            {"scope": "entity"},
            {"scope": 1},
            {"limit": 0},
            {"limit": 501},
            {"limit": True},
            {"limit": "100"},
            {"limit": 100.0},
            {"cursor": "garbage"},
            {"start": 5},
        ):
            with self.subTest(source=source), self.assertRaises(ValidationError):
                history.validate_query(source)
        # Defaults are pinned.
        self.assertEqual(100, history.validate_query({})["limit"])
        self.assertEqual(FILTERS, history.validate_query({})["filters"])

    def test_malformed_ledger_rows_fail_closed(self):
        for docs in (documents(alerts=[{"id": "x"}]),
                     documents(acks=[{"request_id": "y"}]),
                     documents(policies=[{"action": "set_suppression"}])):
            with self.subTest(docs=docs), self.assertRaises(ValidationError):
                history.query_history(*docs, history.validate_query({}))


class HistoryExportTests(unittest.TestCase):
    def fixture(self):
        docs = documents(
            alerts=[alert_row(0),
                    dict(alert_row(1, rule_id="rule-b", at=T0), name='Pump "A", bay 2')],
            acks=[ack_row(0, at=T0)],
            policies=[
                policy_row(0, action="close_alert",
                           parameters={"confirm_condition_active": True,
                                       "reason": 'Pump "A", bay 2'}, at=T0),
                policy_row(1, actor="system", action="expire_suppression",
                           parameters={"policy_id": "p" * 32, "expires_at": T0}, at=T0),
            ],
        )
        return docs, history.query_history(*docs, history.validate_query({}))["records"]

    def test_json_export_bytes_are_canonical_and_reproducible(self):
        docs, records = self.fixture()
        first = history.render_export(records, FILTERS, "json")
        again = history.render_export(records, FILTERS, "json")
        self.assertEqual(first, again)
        # Independent reconstruction of the canonical serialization.
        payload = {
            "schema_version": 1,
            "export": {
                "format": "json",
                "filters": dict(FILTERS),
                "record_count": len(records),
                "records": records,
            },
        }
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":"), allow_nan=False).encode("utf-8")
        self.assertEqual(canonical, first)
        self.assertEqual(hashlib.sha256(canonical).hexdigest(),
                         history.export_sha256(first))
        self.assertFalse(first.endswith(b"\n"))
        self.assertEqual(payload, json.loads(first))
        # Record order does not depend on ledger insertion order.
        shuffled = deepcopy(docs)
        shuffled[0]["alerts"].reverse()
        shuffled[1]["audit"].reverse()
        shuffled[2]["audit"].reverse()
        reordered = history.query_history(*shuffled, history.validate_query({}))["records"]
        self.assertEqual(first, history.render_export(reordered, FILTERS, "json"))

    def test_csv_export_bytes_are_canonical_with_escaping(self):
        docs, records = self.fixture()
        data = history.render_export(records, FILTERS, "csv")
        text = data.decode("utf-8")
        self.assertEqual(data, history.render_export(records, FILTERS, "csv"))
        lines = text.split("\n")
        self.assertEqual("", lines[-1], "CSV must end with exactly one line terminator")
        header = lines[0].split(",")
        self.assertEqual(25, len(header))
        self.assertEqual("kind", header[0])
        self.assertEqual("outcome", header[-1])
        self.assertEqual(1 + len(records), len([line for line in lines if line]))
        # The alert name carries a comma and quotes; csv quoting must survive.
        self.assertIn('"Pump ""A"", bay 2"', text)
        # Sparse columns render None as empty and system rows keep sys tie-break ids.
        self.assertIn(",sys:", text)
        self.assertNotIn("None", text)
        # Empty record set still yields the header row.
        self.assertEqual(lines[0] + "\n", history.render_export([], FILTERS, "csv").decode("utf-8"))

    def test_export_rejects_unknown_formats_and_filters(self):
        docs, records = self.fixture()
        for bad in ("xml", "JSON", "", None, 1):
            with self.subTest(fmt=bad), self.assertRaises(ValidationError):
                history.render_export(records, FILTERS, bad)
        for bad_filters in ({"start": None, "end": None, "rule_id": None},
                            {**FILTERS, "scope": "entity"},
                            {**FILTERS, "extra": 1},
                            {**FILTERS, "start": "not-a-time"}):
            with self.subTest(filters=bad_filters), self.assertRaises(ValidationError):
                history.render_export(records, bad_filters, "json")

    def test_export_sha256_matches_utf8_bytes_for_non_ascii(self):
        docs = documents(alerts=[dict(alert_row(0), name="溫度 過高 🌡")])
        records = history.query_history(*docs, history.validate_query({}))["records"]
        data = history.render_export(records, FILTERS, "json")
        self.assertIn("溫度 過高".encode("utf-8"), data)
        self.assertEqual(hashlib.sha256(data).hexdigest(), history.export_sha256(data))
        self.assertEqual(len(data), len(data.decode("utf-8").encode("utf-8")))

    def test_export_golden_hashes_of_canonical_fixture(self):
        # Canonical bytes pinned at M5-B5 delivery (2026-12-13). The
        # reconstruction test above derives the same bytes independently, so
        # any serialization drift fails here first.
        docs, records = self.fixture()
        json_bytes = history.render_export(records, FILTERS, "json")
        csv_bytes = history.render_export(records, FILTERS, "csv")
        self.assertEqual(1905, len(json_bytes))
        self.assertEqual(
            "9061a3e996b68e3d61564c010533c5e6f33956f1c21e96016637071f84de0acb",
            history.export_sha256(json_bytes),
        )
        self.assertEqual(1381, len(csv_bytes))
        self.assertEqual(
            "935306c92eadd2b1e021ff4dea4ca457abd244f67f94cba972b8da0828a7d1c6",
            history.export_sha256(csv_bytes),
        )


def _key(record):
    kind = {"alert": 0, "acknowledge": 1, "policy": 2}[record["kind"]]
    if record["kind"] == "alert":
        tie = record["id"]
    elif record["kind"] == "acknowledge":
        tie = record["request_id"]
    else:
        tie = record["request_id"] or "sys:%016d" % record["revision"]
    time = record["opened_at"] if record["kind"] == "alert" else record["occurred_at"]
    return (time, kind, tie)


def _b64(payload):
    import base64

    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _shift(value, microseconds):
    return (datetime.fromisoformat(value) + timedelta(microseconds=microseconds)).isoformat()


if __name__ == "__main__":
    unittest.main()