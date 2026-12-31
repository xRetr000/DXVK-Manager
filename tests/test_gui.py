"""Drives the real window (offscreen) with the network and dialogs replaced."""
import sys
import time
import types

import pytest

pytest.importorskip("PyQt6.QtWidgets")
try:
    import winreg  # noqa: F401
except ImportError:
    # Lets these tests run while developing off Windows; the theme
    # and long-path checks only need the lookup to fail.
    stub = types.ModuleType("winreg")
    stub.HKEY_CURRENT_USER = stub.HKEY_LOCAL_MACHINE = None

    def _no_registry(*args):
        raise OSError("no registry")
    stub.OpenKey = _no_registry
    sys.modules["winreg"] = stub

import gui
from conftest import make_archive
from dxvk_manager import DXVKManager
from logger import Logger
from test_manager import _payload, _serve

DLLS = ["d3d9.dll", "d3d10core.dll", "d3d11.dll", "dxgi.dll"]


def _release(version):
    name = f"dxvk-{version}.zip"
    return (make_archive("zip", f"dxvk-{version}", ["x32", "x64"], DLLS, _payload),
            {"tag_name": f"v{version}", "assets": [{"name": name, "browser_download_url": f"http://dl/{name}"}]})


def _wait(app, condition):
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        app.app.processEvents()
        time.sleep(0.01)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(gui, "check_for_update", lambda version: None)
    monkeypatch.setattr(gui.DXVKManagerGUI, "_fetch_releases_for_source", lambda self, source: None)
    monkeypatch.setattr(gui.DXVKManagerGUI, "_save_window_state", lambda self: None)
    for name in ("question", "information", "warning", "critical"):
        monkeypatch.setattr(gui.DarkMessageBox, name, staticmethod(lambda *args: True))
    manager = DXVKManager()
    manager.logger = Logger(str(tmp_path / "log.json"))
    return gui.DXVKManagerGUI(manager)


@pytest.fixture
def game(tmp_path):
    folder = tmp_path / "My Game"
    folder.mkdir()
    (folder / "d3d11.dll").write_bytes(b"ORIGINAL")
    return folder


def _open_library(app):
    app.left_tabs.setCurrentWidget(app.library_tab)
    _wait(app, lambda: not app._library_checking)


def test_library_update_and_restore(app, game):
    with _serve(*_release("2.7")):
        assert app.manager.install_dxvk(str(game), "64-bit", "Direct3D 11", True)

    with _serve(*_release("2.7.1")):
        _open_library(app)
        assert [app.library_table.item(0, c).text() for c in range(4)] == \
            ["My Game", "DXVK", "v2.7", "v2.7.1 available"]
        assert not app.library_restore_btn.isEnabled()

        app.library_table.selectRow(0)
        assert app.library_update_btn.isEnabled() and app.library_restore_btn.isEnabled()
        app.library_update_btn.click()
        assert not app.library_restore_btn.isEnabled()  # nothing else while installing
        _wait(app, app.install_btn.isEnabled)

    assert app.library_table.item(0, 2).text() == "v2.7.1"
    assert app.library_table.item(0, 3).text() == "Up to date"
    assert not app.library_update_btn.isEnabled()

    app.library_restore_btn.click()
    assert app.library_table.rowCount() == 0
    assert not app.library_restore_btn.isEnabled()
    assert (game / "d3d11.dll").read_bytes() == b"ORIGINAL"
    assert not (game / "dxgi.dll").exists()


def test_library_repairs_missing_dlls_with_the_installed_version(app, game):
    with _serve(*_release("2.7.1")):
        assert app.manager.install_dxvk(str(game), "64-bit", "Direct3D 11", True)
        (game / "dxgi.dll").unlink()
        _open_library(app)
        assert app.library_table.item(0, 3).text() == "DLLs missing"
        app.library_table.selectRow(0)
        assert app.library_update_btn.text() == "Reinstall"
        app.library_update_btn.click()
        _wait(app, app.install_btn.isEnabled)
    assert (game / "dxgi.dll").exists()
    assert app.manager.logger.get_logs()[-1]["dxvk_version"] == "v2.7.1"


def test_config_editor_saves_and_reloads(app, game):
    (game / "dxvk.conf").write_text("d3d9.customVendorId = 10de\n")
    app.folder_input.setText(str(game))
    app._load_conf(str(game))
    app.conf_tearfree.setCurrentText("On")
    app.conf_vram.setValue(4096)
    app._save_conf()
    assert (game / "dxvk.conf").read_text() == (
        "d3d9.customVendorId = 10de\ndxvk.tearFree = True\ndxgi.maxDeviceMemory = 4096\n")

    app._reset_conf_defaults()
    app._load_conf(str(game))
    assert app.conf_tearfree.currentText() == "On" and app.conf_vram.value() == 4096
