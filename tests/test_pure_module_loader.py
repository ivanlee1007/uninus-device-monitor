"""Tests for loading pure integration modules."""

from __future__ import annotations

import sys
import unittest
from importlib.machinery import ModuleSpec
from types import ModuleType
from unittest import mock

from tests import pure_module_loader


class PureModuleLoaderTests(unittest.TestCase):
    def test_failed_execution_is_removed_before_retry(self) -> None:
        module_name = "retry_fixture"
        qualified_name = f"{pure_module_loader._PACKAGE_NAME}.{module_name}"

        class FailOnceLoader:
            calls = 0

            def create_module(self, spec: ModuleSpec) -> None:
                return None

            def exec_module(self, module: ModuleType) -> None:
                self.calls += 1
                if self.calls == 1:
                    module.partially_initialized = True
                    raise RuntimeError("fixture execution failure")
                module.initialized = True

        fixture_loader = FailOnceLoader()
        fixture_spec = ModuleSpec(qualified_name, fixture_loader)
        sys.modules.pop(qualified_name, None)
        try:
            with mock.patch.object(
                pure_module_loader.importlib.util,
                "spec_from_file_location",
                return_value=fixture_spec,
            ):
                with self.assertRaisesRegex(RuntimeError, "fixture execution failure"):
                    pure_module_loader.load_pure_module(module_name)

                self.assertNotIn(qualified_name, sys.modules)
                loaded = pure_module_loader.load_pure_module(module_name)

            self.assertEqual(2, fixture_loader.calls)
            self.assertTrue(loaded.initialized)
            self.assertFalse(hasattr(loaded, "partially_initialized"))
        finally:
            sys.modules.pop(qualified_name, None)


if __name__ == "__main__":
    unittest.main()
