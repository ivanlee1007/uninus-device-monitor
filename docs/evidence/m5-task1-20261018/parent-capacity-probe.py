"""Read-only domain boundary probes; isolated stores, never Live HA."""

import asyncio
import json
import sys
from copy import deepcopy
from pathlib import Path

ROOT = next(
    p for p in Path(__file__).resolve().parents if (p / "tests/pure_module_loader.py").is_file()
)
sys.path.insert(0, str(ROOT / "tests"))
from pure_module_loader import load_pure_module  # noqa: E402
from test_alerting import rule  # noqa: E402


class Store:
    def __init__(self, data=None):
        self.data = deepcopy(data)
        self.writes = 0

    async def async_load(self):
        return deepcopy(self.data)

    async def async_save(self, data):
        self.data = deepcopy(data)
        self.writes += 1


async def main():
    model = load_pure_module("alerting")
    operations = load_pure_module("operations")
    source = model.AlertEngine(Store())
    await source.async_load()
    await source.async_save_rule(rule(), 0)
    clock = [1001]
    ledger = Store()
    engine = operations.OperationEngine(ledger, source, clock=lambda: clock[0])
    await engine.async_load()
    ids = []
    for index in range(501):
        await source.async_evaluate({"sensor.temp": "11"}, 1000 + index * 2, index * 2)
        alert_id = source.snapshot()["alerts"][-1]["id"]
        ids.append(alert_id)
        clock[0] = 1001 + index * 2
        await engine.async_acknowledge(alert_id, index, f"{index + 1:032x}", actor_user_id="b" * 32)
        if index < 500:
            await source.async_evaluate({"sensor.temp": "0"}, 1001 + index * 2, index * 2 + 1)
    document = deepcopy(ledger.data)
    assert len(source.document["alerts"]) == model.MAX_ALERTS == 500
    assert len(document["acknowledgements"]) == len(document["audit"]) == 500
    assert ids[0] not in document["acknowledgements"]
    assert ids[-1] in document["acknowledgements"]
    assert set(document["acknowledgements"]) == set(ids[1:])
    reloaded = operations.OperationEngine(ledger, source)
    await reloaded.async_load()
    snapshot = await reloaded.async_snapshot()
    assert snapshot["available"] and snapshot["revision"] == 501
    assert snapshot["alerts"][-1]["status"] == "acknowledged"
    before_writes = ledger.writes
    try:
        await reloaded.async_acknowledge(ids[0], 0, f"{1:032x}", actor_user_id="b" * 32)
    except model.ConflictError:
        pass
    else:
        raise AssertionError("Expired stale retry accepted")
    assert ledger.writes == before_writes and ledger.data == document

    entered = asyncio.Event()

    class BlockedLoad(Store):
        async def async_load(self):
            entered.set()
            await asyncio.Event().wait()

    blocked = BlockedLoad(document)
    loading = operations.OperationEngine(blocked, source)
    task = asyncio.create_task(loading.async_load())
    await entered.wait()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    else:
        raise AssertionError("Load cancellation swallowed")
    unavailable = await loading.async_snapshot()
    assert not unavailable["available"] and not unavailable["alerts"] and not unavailable["audit"]
    assert blocked.writes == 0 and blocked.data == document
    report = {
        "boundary": (
            "Actual pure AlertEngine/OperationEngine; isolated latest-value Store, NOT Live HA"
        ),
        "passed": True, "operationRevision": snapshot["revision"],
        "sourceAlerts": len(source.document["alerts"]),
        "acknowledgements": len(document["acknowledgements"]), "audit": len(document["audit"]),
        "evictedAckAbsent": True, "activeAckRetained": True, "reloadPassed": True,
        "expiredRetryConflictWithoutWrite": True, "loadCancellationFailsClosedWithoutWrite": True,
    }
    Path(__file__).with_suffix(".json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    asyncio.run(main())
