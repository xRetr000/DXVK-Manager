import os
import tempfile
from github_downloader import GithubDownloader, get_downloader
from constants import DLL_MAP, RENDERER_NAMES, RENDERER_DIRECTX_VERSIONS
from file_manager import FileManager
from logger import Logger

# Import GUI at module level for PyInstaller compatibility
# This ensures PyInstaller includes the gui module in the executable
try:
    from gui import DXVKManagerGUI
except ImportError:
    # Fallback if gui module not available (shouldn't happen in normal use)
    DXVKManagerGUI = None

class DXVKManager:
    def __init__(self):
        self.downloader = GithubDownloader()  # kept for backward compatibility
        self.file_manager = FileManager()
        self.logger = Logger()

    def install_dxvk(self, game_folder, architecture, directx_version, backup_enabled,
                      source='official', version=None):
        """
        Main installation logic, shared by DXVK and vkd3d-proton.

        source: 'official' (doitsujin/dxvk), 'gplasync' (Ph42oN/dxvk-gplasync)
                or 'vkd3d-proton' (HansKristian-Work/vkd3d-proton).
        version: a specific release tag_name to install, or None to use the latest.

        The source determines the renderer (DXVK for D3D9/10/11, vkd3d-proton for D3D12),
        and directx_version must be one that renderer actually covers.
        """
        try:
            # Validate inputs
            if not game_folder or not os.path.exists(game_folder):
                raise ValueError(f"Game folder does not exist: {game_folder}")
            
            if architecture not in ["32-bit", "64-bit"]:
                if architecture in ["Not detected", "Unknown", "Error"]:
                    raise ValueError(
                        "Could not detect game architecture (32-bit or 64-bit).\n\n"
                        "Please ensure:\n"
                        "• You selected the folder containing the game's main .exe file\n"
                        "• The .exe file is a valid Windows executable\n"
                        "• The game folder is accessible"
                    )
                else:
                    raise ValueError(f"Invalid architecture: {architecture}")
            
            # Step 1: Get release info for the chosen source/version
            downloader = get_downloader(source)
            self.downloader = downloader  # keep in sync for any external callers
            renderer_name = RENDERER_NAMES[downloader.renderer]

            # A source only covers the DirectX versions of its renderer:
            # DXVK → D3D9/10/11, vkd3d-proton → D3D12. Refuse mismatches up front
            # rather than failing later with "no DLLs found in archive".
            supported_versions = RENDERER_DIRECTX_VERSIONS[downloader.renderer]
            if directx_version not in supported_versions:
                raise ValueError(
                    f"{renderer_name} does not support {directx_version}.\n\n"
                    f"{renderer_name} covers: {', '.join(v for v in supported_versions if v != 'Unknown')}.\n"
                    f"Use {'vkd3d-proton' if directx_version == 'Direct3D 12' else 'DXVK'} for {directx_version} games."
                )

            if version:
                print(f"Fetching {renderer_name} release {version} from {downloader.source_name}...")
            else:
                print(f"Fetching latest {renderer_name} release from {downloader.source_name}...")
            release_info = downloader.get_release_info(version)
            resolved_version = release_info['tag_name']
            download_url = release_info.get('download_url') or release_info.get('zipball_url')
            file_format = release_info.get('download_format', 'tar.gz')

            if not download_url:
                raise ValueError(f"Could not find download URL in release information. The {renderer_name} release may not have a downloadable asset.")

            print(f"{renderer_name} version: {resolved_version}")
            print(f"Download URL: {download_url}")
            print(f"File format: {file_format}")

            # Step 2: Create temporary directory for extraction
            with tempfile.TemporaryDirectory() as temp_dir:
                print(f"Extracting {renderer_name} to temporary directory: {temp_dir}")

                # Step 3: Download and extract the DLLs
                downloader.download_and_extract_dxvk(download_url, temp_dir, architecture, directx_version, file_format)
                
                # Step 4: Determine which DLLs to install
                dlls_to_install = DLL_MAP.get(directx_version, DLL_MAP['Unknown'])
                
                # Verify DLLs were extracted - only check for DLLs that actually exist
                missing_dlls = []
                extracted_dlls = []
                for dll in dlls_to_install:
                    dll_path = os.path.join(temp_dir, dll)
                    if os.path.exists(dll_path):
                        extracted_dlls.append(dll)
                    else:
                        missing_dlls.append(dll)
                
                # If we have at least some DLLs extracted, proceed (especially for Unknown case)
                if not extracted_dlls:
                    raise ValueError(f"Failed to extract any required DLLs. Missing: {', '.join(missing_dlls)}. The {renderer_name} release may have a different structure.")
                
                # Warn about missing DLLs but don't fail if we have some
                if missing_dlls:
                    print(f"Warning: Some DLLs were not found: {', '.join(missing_dlls)}. Continuing with available DLLs: {', '.join(extracted_dlls)}")
                    # Update dlls_to_install to only include what we actually have
                    dlls_to_install = extracted_dlls
                
                # Step 5: Backup existing DLLs if requested
                if backup_enabled:
                    print("Creating backup of existing DLLs...")
                    self.file_manager.backup_dlls(game_folder, dlls_to_install)
                
                # Step 6: Copy the DLLs to game folder
                print(f"Installing {renderer_name} DLLs...")
                self.file_manager.copy_dlls(temp_dir, game_folder, dlls_to_install)
                
                # Verify installation
                installed_dlls = []
                for dll in dlls_to_install:
                    dll_path = os.path.join(game_folder, dll)
                    if os.path.exists(dll_path):
                        installed_dlls.append(dll)
                    else:
                        print(f"Warning: {dll} was not installed successfully.")
                
                if not installed_dlls:
                    raise ValueError(
                        "No DLLs were installed.\n\n"
                        "Possible causes:\n"
                        "• Game folder requires administrator privileges (try running as Admin)\n"
                        "• Game is currently running (close it first)\n"
                        "• Antivirus is blocking file operations\n"
                        "• Folder is read-only or protected"
                    )
                
                # Step 7: Log the installation
                self.logger.log_installation(game_folder, architecture, directx_version, resolved_version,
                                             renderer=renderer_name, source=downloader.source_key)

                print(f"{renderer_name} installation completed successfully! Installed: {', '.join(installed_dlls)}")
                return True
                
        except Exception as e:
            print(f"Installation failed: {str(e)}")
            import traceback
            print(f"Error details: {traceback.format_exc()}")
            return False

    def uninstall_dxvk(self, game_folder):
        """Uninstalls DXVK / vkd3d-proton by restoring backups."""
        try:
            return self.file_manager.restore_dlls(game_folder)
        except Exception as e:
            print(f"Uninstallation failed: {str(e)}")
            return False

def main():
    """Main entry point for the application."""
    if DXVKManagerGUI is None:
        print("Error: GUI module not found!")
        print("Please ensure gui.py is in the same directory as dxvk_manager.py")
        return
    
    manager = DXVKManager()
    
    # Create and run the GUI
    gui = DXVKManagerGUI(manager)
    gui.run()

if __name__ == "__main__":
    main()