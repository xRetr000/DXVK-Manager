"""
The game library: which games currently have DXVK or vkd3d-proton installed.

There is no separate database. The install log says what was installed where, and
the manifest in each game's dxvk_backup folder says whether it is still there.
"""
import os
import re
from dataclasses import dataclass

from constants import DLL_MAP, RENDERER_DIRECTX_VERSIONS, RENDERER_DXVK, RENDERER_NAMES, RENDERER_VKD3D
from github_downloader import DOWNLOADERS, get_downloader
from update_checker import is_newer

# Folders that hold a game's .exe but don't carry the game's name
_GENERIC_FOLDERS = {
    "bin", "bin32", "bin64", "binaries", "win32", "win64", "x86", "x64", "x86_64",
    "game", "build", "release", "retail", "shipping", "system", "exe",
}


@dataclass
class LibraryEntry:
    """One renderer installed in one game folder."""
    name: str
    folder: str
    renderer: str
    version: str
    source: str
    architecture: str
    directx_version: str
    missing_dlls: list

    @property
    def renderer_name(self):
        return RENDERER_NAMES[self.renderer]


def guess_game_name(folder):
    """Turns a game folder path into a readable game name."""
    parts = [p for p in re.split(r"[\\/]+", folder) if p]
    lowered = [p.lower() for p in parts]

    name = parts[-1] if parts else folder
    if "steamapps" in lowered and lowered[lowered.index("steamapps") + 1:][:1] == ["common"] \
            and len(parts) > lowered.index("steamapps") + 2:
        name = parts[lowered.index("steamapps") + 2]
    else:
        # parts[0] is the drive, which is never the game
        for part in reversed(parts[1:]):
            if part.lower() not in _GENERIC_FOLDERS:
                name = part
                break
    return " ".join(re.sub(r"[_.\-]", " ", name).split())


def _source_of(log_entry, renderer):
    """The source an install came from; versions before 0.8 didn't log it."""
    source = log_entry.get("source")
    if source in DOWNLOADERS:
        return source
    if renderer == RENDERER_VKD3D:
        return "vkd3d-proton"
    # GPLAsync tags carry a build number (v2.7.1-1), official ones don't (v2.7.1)
    return "gplasync" if re.search(r"\d-\d+$", str(log_entry.get("dxvk_version", ""))) else "official"


def load_library(log_entries, read_manifest):
    """
    Returns (entries, unreachable): every install that is still in place, sorted by
    name, and the number of logged game folders that can't be found right now.

    read_manifest: function returning the DLLs recorded as installed in a folder.
    """
    latest = {}  # (folder, renderer) → newest log entry
    for log_entry in log_entries:
        folder = log_entry.get("game_path")
        if not folder:
            continue
        renderer = RENDERER_VKD3D if log_entry.get("renderer") == RENDERER_NAMES[RENDERER_VKD3D] else RENDERER_DXVK
        latest[os.path.normcase(os.path.abspath(folder)), renderer] = log_entry

    entries = []
    unreachable = set()
    for (folder_key, renderer), log_entry in latest.items():
        folder = os.path.normpath(log_entry["game_path"])
        if not os.path.isdir(folder):
            unreachable.add(folder_key)
            continue

        covered = {dll for v in RENDERER_DIRECTX_VERSIONS[renderer] for dll in DLL_MAP[v]}
        installed = [dll for dll in read_manifest(folder) if dll in covered]
        if not installed:
            continue  # restored since

        # DXVK may have been installed twice for different DirectX versions, in
        # which case an update has to cover all of its DLLs.
        directx_version = log_entry.get("directx_version", "Unknown")
        if not set(installed) <= set(DLL_MAP.get(directx_version, [])):
            directx_version = "Unknown" if renderer == RENDERER_DXVK else "Direct3D 12"

        entries.append(LibraryEntry(
            name=guess_game_name(folder),
            folder=folder,
            renderer=renderer,
            version=str(log_entry.get("dxvk_version", "Unknown")),
            source=_source_of(log_entry, renderer),
            architecture=log_entry.get("architecture", "Unknown"),
            directx_version=directx_version,
            missing_dlls=[d for d in installed if not os.path.exists(os.path.join(folder, d))],
        ))
    entries.sort(key=lambda e: (e.name.lower(), e.folder.lower(), e.renderer))
    return entries, len(unreachable)


def fetch_latest_versions(sources):
    """Returns {source: newest release tag}. Sources that can't be reached are left out."""
    latest = {}
    for source in sources:
        try:
            latest[source] = get_downloader(source).get_release_info(None)["tag_name"]
        except Exception as e:
            print(f"Could not check the latest version of {source}: {e}")
    return latest


def has_update(entry, latest_tag):
    """True if latest_tag is a different, not older, release than the installed one."""
    return bool(latest_tag) and latest_tag != entry.version and not is_newer(entry.version, latest_tag)
