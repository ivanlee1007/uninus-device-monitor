"""Single-request JSON bridge to the actual pure AlertEngine for Node tests.

Run with Python 3.11+; stdin is {document?, save?, evaluate?, restart?}.
Only transport, JSON-backed storage and notification dispatch are simulated.
No Home Assistant imports, filesystem persistence or live service calls occur.
Every invocation reloads and validates the previous saved JSON document.
"""

from __future__ import annotations

import asyncio
import json
import sys

from pure_module_loader import load_pure_module

alerting = load_pure_module("alerting")


class JsonStore:
    """Use serialized copies so reloads cannot share engine object references."""

    def __init__(self, document):
        self.serialized = None if document is None else json.dumps(document, allow_nan=False)

    async def async_load(self):
        return None if self.serialized is None else json.loads(self.serialized)

    async def async_save(self, document):
        validated = alerting.validate_document(document)
        self.serialized = json.dumps(validated, ensure_ascii=False, allow_nan=False)


async def export_contract(request):
    store = JsonStore(request.get("document"))
    dispatched = []

    async def record_notification(action):
        # A recorder, never HA: fail closed if any non-notification slips through.
        if action["service"] != "persistent_notification.create":
            raise AssertionError("Only simulated persistent notifications are allowed")
        dispatched.append(action)

    engine = alerting.AlertEngine(store, record_notification)
    await engine.async_load()
    if not engine.snapshot()["available"]:
        raise AssertionError("Contract input did not load as valid engine storage")

    if "save" in request:
        payload = request["save"]
        if payload["type"] != "uninus_device_monitor/save_rule":
            raise AssertionError("Expected the card's actual save_rule wire payload")
        await engine.async_save_rule(payload["rule"], payload["expected_revision"])
    if "evaluate" in request:
        evaluation = request["evaluate"]
        states = {
            rule["entity_id"]: evaluation["value"]
            for rule in engine.snapshot()["rules"]
        }
        await engine.async_evaluate(states, evaluation["time"], evaluation["time"])
    if request.get("restart"):
        engine.stop()
        engine = alerting.AlertEngine(store, record_notification)
        await engine.async_load()

    # The initial empty document has not needed a write yet. After mutations,
    # export only the store's saved copy, not a fabricated public response.
    persisted = await store.async_load()
    if persisted is None:
        persisted = engine.document
    persisted = alerting.validate_document(persisted)
    if persisted != engine.document:
        raise AssertionError("Published engine state differs from persisted JSON")
    return {"snapshot": engine.snapshot(), "document": persisted, "dispatched": dispatched}


if __name__ == "__main__":
    result = asyncio.run(export_contract(json.load(sys.stdin)))
    json.dump(result, sys.stdout, ensure_ascii=False, allow_nan=False)
    sys.stdout.write("\n")
