"""Packaging version contract tests."""

from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class VersionContractTests(unittest.TestCase):
    def test_hacs_minimum_matches_pinned_framework_test_target(self) -> None:
        minimum = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))["homeassistant"]
        self.assertEqual("2026.9.1", minimum)
        workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn(f"homeassistant=={minimum}", workflow)

    def test_manifest_pyproject_and_runtime_version_match(self) -> None:
        manifest_version = json.loads(
            (ROOT / "custom_components/uninus_device_monitor/manifest.json").read_text(
                encoding="utf-8"
            )
        )["version"]
        pyproject_line = next(
            line
            for line in (ROOT / "pyproject.toml").read_text(encoding="utf-8").splitlines()
            if line.startswith("version = ")
        )
        pyproject_version = ast.literal_eval(pyproject_line.split("=", 1)[1].strip())
        const_line = next(
            line
            for line in (ROOT / "custom_components/uninus_device_monitor/const.py")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.startswith("VERSION = ")
        )
        runtime_version = ast.literal_eval(const_line.split("=", 1)[1].strip())

        self.assertEqual(manifest_version, "0.8.1")
        self.assertEqual(manifest_version, pyproject_version)
        self.assertEqual(manifest_version, runtime_version)

        card_version_line = next(
            line
            for line in (
                ROOT
                / "custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js"
            )
            .read_text(encoding="utf-8")
            .splitlines()
            if line.startswith("const CARD_VERSION = ")
        )
        card_version = ast.literal_eval(card_version_line.split("=", 1)[1].strip().rstrip(";"))
        self.assertEqual(manifest_version, card_version)


if __name__ == "__main__":
    unittest.main()
