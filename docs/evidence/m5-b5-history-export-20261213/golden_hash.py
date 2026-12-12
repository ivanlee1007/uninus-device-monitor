"""Evidence helper: sha256 of the canonical M5-B5 export fixtures.

Builds the exact HistoryExportTests fixture (tests/test_history.py), renders
both export formats through the shipped pure module and prints byte lengths
and sha256 digests for the delivery evidence record.
"""

import hashlib
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1] / "repo"
sys.path.insert(0, str(REPO / "tests"))

from pure_module_loader import load_pure_module  # noqa: E402

history = load_pure_module("history")
import test_history  # noqa: E402

case = test_history.HistoryExportTests("test_json_export_bytes_are_canonical_and_reproducible")
docs, records = case.fixture()
filters = test_history.FILTERS
print("records:", len(records))
for fmt in ("json", "csv"):
    data = history.render_export(records, filters, fmt)
    print(f"{fmt}: bytes={len(data)} sha256={hashlib.sha256(data).hexdigest()}")
    again = history.render_export(records, filters, fmt)
    assert again == data, "reproducibility violated"
print("reproducible: yes")