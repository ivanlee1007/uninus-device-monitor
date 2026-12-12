import pathlib
import sys
import types

# HA core's runner imports fcntl (POSIX-only); Windows dev boxes need a stub
# so pytest_homeassistant_custom_component can import homeassistant.runner.
if "fcntl" not in sys.modules:
    _fcntl = types.ModuleType("fcntl")
    _fcntl.LOCK_EX = 2
    _fcntl.LOCK_SH = 1
    _fcntl.LOCK_UN = 8
    _fcntl.LOCK_NB = 4
    _fcntl.flock = lambda *a, **k: None
    sys.modules["fcntl"] = _fcntl

ROOT = pathlib.Path(__file__).parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest_plugins = "pytest_homeassistant_custom_component"


import pytest


@pytest.hookimpl(trylast=True)
def pytest_runtest_setup() -> None:
    # PHCC blocks sockets for tests (Linux: asyncio self-pipe is AF_UNIX and
    # allowed; on Windows socketpair falls back to AF_INET and gets blocked).
    # Re-enable sockets for this repo's real-core tests: nothing here opens
    # external network connections.
    import pytest_socket

    pytest_socket.enable_socket()