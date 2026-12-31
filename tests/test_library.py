import os
from unittest.mock import MagicMock, patch

import pytest

import library
from file_manager import FileManager
from library import LibraryEntry, fetch_latest_versions, guess_game_name, has_update, load_library


def _log(folder, version="v2.7.1", renderer="DXVK", directx="Direct3D 11", **extra):
    return {"game_path": str(folder), "architecture": "64-bit", "directx_version": directx,
            "renderer": renderer, "dxvk_version": version, **extra}


def _install(folder, dlls):
    """Leaves a folder the way an install does: manifest plus DLLs."""
    folder.mkdir(parents=True, exist_ok=True)
    FileManager().backup_dlls(str(folder), dlls)
    for dll in dlls:
        (folder / dll).write_bytes(b"dxvk")
    return folder


def _load(logs):
    return load_library(logs, FileManager().read_manifest)


@pytest.mark.parametrize("folder,name", [
    (r"D:\SteamLibrary\steamapps\common\Crysis 3\Bin32", "Crysis 3"),
    ("C:/Program Files (x86)/Steam/steamapps/common/Hades II/Ship", "Hades II"),
    (r"E:\Games\GTA_IV", "GTA IV"),
    (r"E:\Games\Some-Game\Binaries\Win64", "Some Game"),
    (r"C:\bin", "bin"),
])
def test_guess_game_name(folder, name):
    assert guess_game_name(folder) == name


def test_only_installed_games_are_listed(tmp_path):
    installed = _install(tmp_path / "Beta", ["d3d11.dll", "dxgi.dll"])
    restored = _install(tmp_path / "Alpha", ["d3d11.dll", "dxgi.dll"])
    assert FileManager().restore_dlls(str(restored))

    entries, unreachable = _load([_log(installed), _log(restored), _log(tmp_path / "deleted")])
    assert [e.name for e in entries] == ["Beta"]
    assert unreachable == 1


def test_newest_install_wins_and_renderers_are_separate(tmp_path):
    game = _install(tmp_path / "Game", ["d3d11.dll", "dxgi.dll"])
    _install(game, ["d3d12.dll", "d3d12core.dll"])
    entries, _ = _load([
        _log(game, "v2.6"),
        _log(game, "v3.0.1", renderer="vkd3d-proton", directx="Direct3D 12"),
        _log(os.path.join(str(game), ""), "v2.7.1"),
    ])
    assert [(e.renderer_name, e.version, e.source) for e in entries] == [
        ("DXVK", "v2.7.1", "official"), ("vkd3d-proton", "v3.0.1", "vkd3d-proton")]


def test_missing_dlls_are_reported(tmp_path):
    game = _install(tmp_path / "Game", ["d3d11.dll", "dxgi.dll"])
    (game / "dxgi.dll").unlink()
    assert _load([_log(game)])[0][0].missing_dlls == ["dxgi.dll"]


def test_update_covers_dlls_of_every_directx_version_installed(tmp_path):
    game = _install(tmp_path / "Game", ["d3d9.dll", "dxgi.dll"])
    _install(game, ["d3d11.dll", "dxgi.dll"])
    assert _load([_log(game, directx="Direct3D 9"), _log(game)])[0][0].directx_version == "Unknown"


@pytest.mark.parametrize("entry,source", [
    ({"version": "v2.7.1-1"}, "gplasync"),
    ({"version": "v2.7.1"}, "official"),
    ({"version": "v2.7.1", "source": "gplasync"}, "gplasync"),
    ({"version": "v2.7.1", "source": None}, "official"),
])
def test_source_is_inferred_for_old_log_entries(tmp_path, entry, source):
    game = _install(tmp_path / "Game", ["d3d11.dll", "dxgi.dll"])
    assert _load([_log(game, **entry)])[0][0].source == source


@pytest.mark.parametrize("installed,latest,expected", [
    ("v2.7", "v2.7.1", True),
    ("v2.7.1-1", "v2.7.1-2", True),
    ("v2.7.1", "v2.7.1", False),
    ("v3.0", "v2.7.1", False),
    ("v2.7", None, False),
])
def test_has_update(installed, latest, expected):
    entry = LibraryEntry("Game", "C:/Game", "dxvk", installed, "official", "64-bit", "Direct3D 11", [])
    assert has_update(entry, latest) is expected


def test_unreachable_source_does_not_hide_the_others():
    def downloader(source):
        d = MagicMock()
        if source == "gplasync":
            d.get_release_info.side_effect = OSError("offline")
        else:
            d.get_release_info.return_value = {"tag_name": "v3.2.1"}
        return d

    with patch.object(library, "get_downloader", downloader):
        assert fetch_latest_versions(["gplasync", "official"]) == {"official": "v3.2.1"}
