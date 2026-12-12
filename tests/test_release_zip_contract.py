"""Release-zip packaging contract tests (verification coverage for the M6 builder)."""
from __future__ import annotations

import importlib.util
import io
import json
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location(
    "build_release_zip", ROOT / "scripts" / "build_release_zip.py"
)
assert _spec is not None and _spec.loader is not None
builder = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(builder)


class ReleaseZipContractTests(unittest.TestCase):
    def test_collect_files_excludes_caches_and_includes_shipped_material(self) -> None:
        files = builder.collect_files()
        rel = [p.relative_to(builder.PACKAGE_DIR).as_posix() for p in files]
        self.assertIn("manifest.json", rel)
        self.assertIn("const.py", rel)
        self.assertIn("www/uninus-device-monitor-card.js", rel)
        self.assertIn("translations/en.json", rel)
        self.assertFalse([r for r in rel if "__pycache__" in r or r.endswith(".pyc")])
        self.assertFalse([r for r in rel if r.startswith(("tests/", "docs/", "demo/"))])

    def test_zip_roundtrip_matches_package_bytes_and_version(self) -> None:
        manifest = json.loads(
            (builder.PACKAGE_DIR / "manifest.json").read_text(encoding="utf-8")
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in builder.collect_files():
                archive.write(path, path.relative_to(ROOT).as_posix())
        buf.seek(0)
        with zipfile.ZipFile(buf) as archive:
            inner_manifest = json.loads(
                archive.read("custom_components/uninus_device_monitor/manifest.json")
            )
            self.assertEqual(inner_manifest["version"], manifest["version"])
            card_in_zip = archive.read(
                "custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js"
            )
        card_on_disk = (
            builder.PACKAGE_DIR / "www" / "uninus-device-monitor-card.js"
        ).read_bytes()
        self.assertEqual(card_in_zip, card_on_disk)


if __name__ == "__main__":
    unittest.main()