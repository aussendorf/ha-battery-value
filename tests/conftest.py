import os
import pathlib

import pytest

pytest_plugins = "pytest_homeassistant_custom_component"

# Das Test-Plugin sucht Integrationen in seinem eigenen testing_config-Ordner;
# dorthin wird die Integration per Symlink eingehängt.
import pytest_homeassistant_custom_component as _p

_cc = pathlib.Path(_p.__file__).parent / "testing_config" / "custom_components"
_cc.mkdir(exist_ok=True)
_link = _cc / "battery_value"
_src = pathlib.Path(__file__).parent.parent / "custom_components" / "battery_value"
if _link.is_symlink() and pathlib.Path(os.readlink(_link)) != _src:
    _link.unlink()
if not _link.is_symlink():
    os.symlink(_src, _link)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield
