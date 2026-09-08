"""Load pure integration modules without executing Home Assistant package setup."""

from __future__ import annotations

import importlib.util
import sys
from importlib.machinery import ModuleSpec
from pathlib import Path
from types import ModuleType

_PACKAGE_NAME = "uninus_device_monitor_pure"
_PACKAGE_PATH = (
    Path(__file__).parents[1] / "custom_components" / "uninus_device_monitor"
)


def load_pure_module(module_name: str) -> ModuleType:
    """Load an integration module under a synthetic package for relative imports."""
    package = sys.modules.get(_PACKAGE_NAME)
    if package is None:
        package = ModuleType(_PACKAGE_NAME)
        package.__package__ = _PACKAGE_NAME
        package.__path__ = [str(_PACKAGE_PATH)]
        package.__spec__ = ModuleSpec(_PACKAGE_NAME, loader=None, is_package=True)
        sys.modules[_PACKAGE_NAME] = package

    qualified_name = f"{_PACKAGE_NAME}.{module_name}"
    loaded = sys.modules.get(qualified_name)
    if loaded is not None:
        return loaded

    module_path = _PACKAGE_PATH / f"{module_name}.py"
    spec = importlib.util.spec_from_file_location(qualified_name, module_path)
    if spec is None or spec.loader is None:  # pragma: no cover
        raise RuntimeError(f"Cannot load pure module from {module_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[qualified_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(qualified_name, None)
        raise
    return module
