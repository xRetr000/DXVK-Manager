# Changelog

All notable changes to the DXVK Manager Tool will be documented in this file.

## [0.8.0] - Unreleased

### Added
- **Game library.** A new Library tab lists every game that has DXVK or vkd3d-proton
  installed, with its version and whether a newer release is out. Games can be
  updated or restored from the list, and an install whose DLLs went missing can be
  repaired. Games installed with earlier versions show up as well.
- **Update notifications.** On launch the app checks GitHub in the background for a
  newer release and, if there is one, shows a banner with a link to the release
  page. It never downloads or installs anything itself, and stays silent when
  offline or rate-limited. The window title now shows the running version.

### Fixed
- **Config Editor settings that had no effect.** Tear-Free was saved as `On`/`Off`,
  which DXVK ignores (it expects `True`/`False`), and Max VRAM was saved under a name
  DXVK doesn't read (now `dxgi.maxDeviceMemory`). Opening and saving an existing
  config repairs it.
- The frame rate cap now also works with DXVK versions before 3.0.
- Saving no longer deletes comments, other options or per-game sections from
  `dxvk.conf`.
- Settings left at their default are no longer written, so they don't override the
  fixes DXVK has built in for specific games.
- PCGamingWiki search uses the game's name instead of `Win64` or `Bin32` when the
  `.exe` is in such a subfolder.

### Changed
- Async shader compilation is labelled as GPLAsync-only and shown as on by default,
  matching what GPLAsync does.

### Removed
- Async Threads, Shader Cache and Log Level from the Config Editor. DXVK doesn't read
  any of them from `dxvk.conf`.

## [0.7.0] - 2026-09-25

### Added
- **Direct3D 12 support via vkd3d-proton.** DXVK doesn't cover D3D12, so D3D12
  games now install [vkd3d-proton](https://github.com/HansKristian-Work/vkd3d-proton)
  (`d3d12.dll` + `d3d12core.dll`) instead. A **Renderer** selector sits above the
  source dropdown and picks between DXVK (D3D9/10/11) and vkd3d-proton (D3D12);
  the source and version lists follow the renderer you choose.
- Detection now pre-selects vkd3d-proton for D3D12-only games, and a manual
  DirectX override always wins over auto-detection.
- Installing a source that can't handle the game's DirectX version is refused
  up front, before anything is downloaded.
- Extraction support for `.tar.zst` archives (the format vkd3d-proton ships),
  adding a `zstandard` dependency.
- Install log entries now record which renderer was used.
- Release builds are produced by a tag-triggered GitHub Actions workflow.

### Fixed
- **Reinstalling no longer destroys the original DLL backup.** Upgrading DXVK
  (or adding vkd3d-proton alongside it) without uninstalling first used to copy
  the *previously installed* DLL over the backup, permanently losing the game's
  original file. The first backup of each DLL is now kept, and the install
  manifest is merged across installs so uninstall removes everything.
- **DirectX detection actually works now.** It previously only looked for
  `d3d*.dll` files sitting in the game folder — which most games don't ship —
  and was fooled by DXVK's own DLLs after an install. It now reads the PE import
  table of the game executable and of the largest sibling DLLs (engines like
  Unity do their Direct3D work in a runtime DLL, not the `.exe`), falling back to
  shipped DLLs and then to string references. The log says which method was used.
- **No more spurious "run as Administrator" errors.** Write access is now checked
  by actually attempting a write instead of guessing from a Program Files path
  prefix, so user-writable Steam libraries under `Program Files (x86)` just work.
- The build script no longer aborts when a previous `build/` folder is briefly
  locked by antivirus or Explorer, and it now reports failure via its exit code
  so `BUILD.bat` stops claiming success after a failed build.
- CI was failing on every run (it ran on Linux, where `FileManager` can't import
  `winreg`); it now runs on Windows, matching the only platform the tool supports.

### Changed
- Install / Restore and Save / Reset buttons are pinned below the scroll area so
  they're always visible — previously the Install button could sit below the fold.
- The two panels are in a resizable splitter, and window size, position and split
  are remembered between sessions.
- Form labels are no longer drawn inside input-like boxes, and sections are flat
  headers instead of nested cards.
- Minimum Python version is now 3.10 (PyQt6 requires 3.8+; 3.10–3.12 are tested).

## [0.1.0] - 2025-07-12

### Added
- Initial release of DXVK Manager Tool
- Automatic game architecture detection (32-bit/64-bit) via PE header analysis
- DirectX version detection by scanning for existing DLLs (d3d9.dll, d3d10.dll, d3d11.dll)
- Automatic download of latest DXVK releases from GitHub
- Smart installation of appropriate DXVK DLLs based on game requirements
- Automatic backup creation before installing DXVK
- Complete uninstallation with backup restoration
- JSON-based installation logging
- Intuitive Tkinter-based GUI with:
  - Game folder browser
  - Auto-detection display
  - Manual DirectX version override
  - Backup option toggle
  - Real-time status messages
  - Installation progress tracking
- Comprehensive error handling and user feedback
- Unit tests for core modules
- Integration tests for complete workflow
- Detailed documentation and troubleshooting guide

### Features
- **Core Functionality:**
  - Browse and select game folders
  - PE header analysis for architecture detection
  - DirectX DLL scanning for version detection
  - GitHub API integration for latest DXVK downloads
  - Intelligent DLL extraction and installation
  
- **Safety Features:**
  - Automatic backup of existing DLLs
  - Safe uninstallation with backup restoration
  - Installation activity logging
  - Error handling and recovery
  
- **User Experience:**
  - Clean, intuitive GUI design
  - Real-time status updates
  - Manual override options
  - Comprehensive help documentation

### Technical Details
- Built with Python 3.7+ and Tkinter
- Modular architecture with separate concerns
- Cross-platform compatible (Windows focus)
- Minimal dependencies (pefile, requests)
- Comprehensive test coverage

### Known Limitations
- Windows-only functionality (by design)
- Requires internet connection for DXVK downloads
- Some antivirus software may flag DXVK DLLs
- Limited to DirectX 9/10/11 games

### Future Enhancements
- Standalone executable distribution
- Enhanced game compatibility detection
- Automatic DXVK configuration optimization
- Batch processing for multiple games
- Integration with game launchers

