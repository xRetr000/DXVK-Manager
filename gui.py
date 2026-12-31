import sys
import os
import io
import webbrowser
import urllib.parse
from contextlib import redirect_stdout, redirect_stderr
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QLineEdit, QTextEdit, QComboBox, QCheckBox,
    QFileDialog, QMessageBox, QFrame, QScrollArea, QDialog,
    QTabWidget, QSpinBox, QListWidget, QSplitter,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView
)
from PyQt6.QtCore import Qt, QThread, QObject, pyqtSignal, QSize, QSettings
from PyQt6.QtGui import QFont, QPalette, QColor, QIcon
import threading
import conf_file
import library
from constants import APP_VERSION, RENDERER_DXVK, RENDERER_VKD3D, RENDERER_NAMES
from update_checker import check_for_update, RELEASES_PAGE

class InstallationThread(QThread):
    """Thread for running DXVK installation without blocking UI."""
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal(bool, str)
    
    def __init__(self, manager, game_folder, architecture, directx_version, backup_enabled,
                 source='official', version=None, renderer_name='DXVK'):
        super().__init__()
        self.manager = manager
        self.game_folder = game_folder
        self.architecture = architecture
        self.directx_version = directx_version
        self.backup_enabled = backup_enabled
        self.source = source
        self.version = version
        self.renderer_name = renderer_name

    def run(self):
        """Run the installation in the background thread."""
        try:
            name = self.renderer_name
            self.log_signal.emit(f"Starting {name} installation...")
            self.log_signal.emit(f"Game folder: {self.game_folder}")
            self.log_signal.emit(f"Architecture: {self.architecture}")
            self.log_signal.emit(f"DirectX version: {self.directx_version}")
            self.log_signal.emit(f"Renderer: {name}")
            self.log_signal.emit(f"Source: {self.source}")
            self.log_signal.emit(f"Version: {self.version or 'Latest'}")
            self.log_signal.emit(f"Backup enabled: {self.backup_enabled}")
            self.log_signal.emit("")  # Empty line for readability

            if self.isInterruptionRequested():
                return

            # Capture print statements and errors
            stdout_capture = io.StringIO()
            stderr_capture = io.StringIO()

            try:
                with redirect_stdout(stdout_capture), redirect_stderr(stderr_capture):
                    success = self.manager.install_dxvk(
                        self.game_folder,
                        self.architecture,
                        self.directx_version,
                        self.backup_enabled,
                        source=self.source,
                        version=self.version
                    )

                if self.isInterruptionRequested():
                    return
                
                # Emit captured stdout
                stdout_output = stdout_capture.getvalue()
                if stdout_output:
                    for line in stdout_output.strip().split('\n'):
                        if line.strip():
                            self.log_signal.emit(line)
                
                # Emit captured stderr
                stderr_output = stderr_capture.getvalue()
                if stderr_output:
                    self.log_signal.emit("")
                    self.log_signal.emit("Errors/Warnings:")
                    for line in stderr_output.strip().split('\n'):
                        if line.strip():
                            self.log_signal.emit(f"  {line}")
                
                if success:
                    self.log_signal.emit("")
                    self.log_signal.emit(f"✓ {name} installation completed successfully!")
                    self.finished_signal.emit(True, f"{name} installation completed successfully!")
                else:
                    self.log_signal.emit("")
                    self.log_signal.emit(f"✗ {name} installation failed.")
                    error_details = stdout_output + stderr_output
                    if error_details.strip():
                        error_msg = f"{name} installation failed. Check the log above for details."
                    else:
                        error_msg = f"{name} installation failed. No error details available."
                    self.finished_signal.emit(False, error_msg)
                    
            except Exception as e:
                import traceback
                error_trace = traceback.format_exc()
                self.log_signal.emit("")
                self.log_signal.emit("✗ Installation error occurred:")
                self.log_signal.emit(f"  {str(e)}")
                self.log_signal.emit("")
                self.log_signal.emit("Full error traceback:")
                for line in error_trace.split('\n'):
                    if line.strip():
                        self.log_signal.emit(f"  {line}")
                
                self.finished_signal.emit(False, f"Installation error: {str(e)}")
                
        except Exception as e:
            import traceback
            error_msg = str(e)
            error_trace = traceback.format_exc()
            self.log_signal.emit(f"✗ Critical error: {error_msg}")
            self.log_signal.emit("")
            self.log_signal.emit("Error traceback:")
            for line in error_trace.split('\n'):
                if line.strip():
                    self.log_signal.emit(f"  {line}")
            self.finished_signal.emit(False, f"Critical error: {error_msg}")

class ReleaseFetchThread(QThread):
    """Fetches the recent release list for a DXVK / vkd3d-proton source without blocking the UI."""
    releases_signal = pyqtSignal(list)
    error_signal = pyqtSignal(str)

    def __init__(self, source_key, limit=10):
        super().__init__()
        self.source_key = source_key
        self.limit = limit

    def run(self):
        try:
            from github_downloader import get_downloader
            downloader = get_downloader(self.source_key)
            releases = downloader.get_releases(limit=self.limit)
            if self.isInterruptionRequested():
                return
            self.releases_signal.emit(releases)
        except Exception as e:
            if not self.isInterruptionRequested():
                self.error_signal.emit(str(e))


class DetectionThread(QThread):
    """Thread for analyzing game folder without blocking UI."""
    detected_signal = pyqtSignal(str, str)  # architecture, directx
    log_signal = pyqtSignal(str)
    exe_picker_signal = pyqtSignal(list)  # emitted when multiple .exe files found
    
    def __init__(self, folder):
        super().__init__()
        self.folder = folder
    
    def run(self):
        """Analyze the game folder."""
        self.log_signal.emit(f"Analyzing folder: {self.folder}")

        try:
            if not os.path.exists(self.folder):
                self.log_signal.emit("Error: Folder does not exist.")
                self.detected_signal.emit("Error", "Error")
                return

            if self.isInterruptionRequested():
                return

            # Find .exe files (Windows only)
            exe_files = []

            # Search recursively (limited depth)
            for root, dirs, files in os.walk(self.folder):
                if self.isInterruptionRequested():
                    return
                depth = root[len(self.folder):].count(os.sep)
                if depth > 1:  # Only go 1 level deep
                    dirs[:] = []

                for f in files:
                    if f.lower().endswith('.exe'):
                        exe_files.append(os.path.join(root, f))

            # Also check root folder
            if not exe_files:
                try:
                    exe_files = [os.path.join(self.folder, f) 
                                for f in os.listdir(self.folder) 
                                if f.lower().endswith('.exe')]
                except PermissionError:
                    self.log_signal.emit("Error: Cannot access folder. You may need administrator privileges.")
                    self.detected_signal.emit("Error", "Error")
                    return
            
            if not exe_files:
                self.log_signal.emit("No .exe files found in the selected folder.")
                self.log_signal.emit("Tip: Make sure you selected the folder containing the game's main executable.")
                self.detected_signal.emit("Not found", "Not found")
                return
            
            if len(exe_files) > 1:
                self.log_signal.emit(f"Multiple .exe files found: {len(exe_files)} files")
                self.log_signal.emit("Please select the main game executable from the list.")
                self.exe_picker_signal.emit(exe_files)
                return  # GUI will handle the rest after user picks

            if self.isInterruptionRequested():
                return

            exe_path = exe_files[0]

            # Analyze architecture and DirectX
            try:
                from exe_analyzer import get_exe_architecture, detect_directx_details
                arch = get_exe_architecture(exe_path)
                self.log_signal.emit(f"Architecture detected: {arch}")

                dx_info = detect_directx_details(os.path.dirname(exe_path), exe_path)
                dx_versions = dx_info["versions"]
                if dx_versions and dx_versions[0] != "Unknown":
                    dx_text = ", ".join(dx_versions)
                    self.log_signal.emit(f"DirectX versions detected: {dx_text} (via {dx_info['method']})")
                else:
                    dx_text = "Not detected"
                    self.log_signal.emit("DirectX version not detected. Use the Override dropdown to pick one.")
                
                self.detected_signal.emit(arch, dx_text)
                
            except Exception as e:
                self.log_signal.emit(f"Error during analysis: {str(e)}")
                self.detected_signal.emit("Error", "Error")
                
        except Exception as e:
            self.log_signal.emit(f"Error accessing folder: {str(e)}")
            self.detected_signal.emit("Error", "Error")

class UpdateCheckSignals(QObject):
    """Carries the update-check result from its background thread to the UI thread."""
    update_available = pyqtSignal(str, str)  # version tag, release page URL


class LatestVersionSignals(QObject):
    """Carries the newest release tags from their background thread to the UI thread."""
    fetched = pyqtSignal(dict)  # source key → release tag


class ModernCard(QFrame):
    """A modern card widget with rounded corners and shadow effect."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        # Scope to this widget only — an unscoped QFrame rule would cascade to
        # every child QLabel (which derives from QFrame) and box the text.
        self.setObjectName("modernCard")
        self.setStyleSheet("""
            QFrame#modernCard {
                background-color: #2D2D2D;
                border-radius: 8px;
                border: 1px solid #404040;
            }
        """)

class DarkMessageBox(QDialog):
    """Custom dark-themed message box to match the application's dark mode."""
    def __init__(self, parent=None, title="", message="", icon_type="question"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.MSWindowsFixedSizeDialogHint)
        self.setModal(True)
        self.result_button = None
        
        # Dark theme styling - Windows 11 dark mode
        self.setStyleSheet("""
            QDialog {
                background-color: #202020;
                color: #FFFFFF;
            }
            QLabel {
                color: #E0E0E0;
                background-color: transparent;
            }
            QPushButton {
                background-color: #0078D4;
                color: white;
                border: none;
                padding: 8px 20px;
                border-radius: 4px;
                font-weight: 600;
                min-width: 80px;
            }
            QPushButton:hover {
                background-color: #106EBE;
            }
            QPushButton:pressed {
                background-color: #005A9E;
            }
            QPushButton#secondary {
                background-color: #5A5A5A;
                color: white;
            }
            QPushButton#secondary:hover {
                background-color: #6A6A6A;
            }
            QPushButton#secondary:pressed {
                background-color: #4A4A4A;
            }
        """)
        
        # Layout
        layout = QVBoxLayout(self)
        layout.setSpacing(20)
        layout.setContentsMargins(25, 25, 25, 25)
        
        # Icon and message layout
        content_layout = QHBoxLayout()
        content_layout.setSpacing(20)
        
        # Icon label with circular background
        icon_label = QLabel()
        icon_label.setAlignment(Qt.AlignmentFlag.AlignTop)
        if icon_type == "question":
            icon_label.setText("?")
            icon_label.setStyleSheet("""
                QLabel {
                    font-size: 36pt;
                    color: #0078D4;
                    font-weight: bold;
                    min-width: 50px;
                    max-width: 50px;
                    min-height: 50px;
                    max-height: 50px;
                    background-color: #1A3A4D;
                    border-radius: 25px;
                    padding: 0px;
                }
            """)
            icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        elif icon_type == "warning":
            icon_label.setText("!")
            icon_label.setStyleSheet("""
                QLabel {
                    font-size: 36pt;
                    color: #FFB900;
                    font-weight: bold;
                    min-width: 50px;
                    max-width: 50px;
                    min-height: 50px;
                    max-height: 50px;
                    background-color: #4A3A1A;
                    border-radius: 25px;
                    padding: 0px;
                }
            """)
            icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        elif icon_type == "critical":
            icon_label.setText("✗")
            icon_label.setStyleSheet("""
                QLabel {
                    font-size: 36pt;
                    color: #E81123;
                    font-weight: bold;
                    min-width: 50px;
                    max-width: 50px;
                    min-height: 50px;
                    max-height: 50px;
                    background-color: #4A1A1A;
                    border-radius: 25px;
                    padding: 0px;
                }
            """)
            icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        elif icon_type == "information":
            icon_label.setText("i")
            icon_label.setStyleSheet("""
                QLabel {
                    font-size: 36pt;
                    color: #0078D4;
                    font-weight: bold;
                    min-width: 50px;
                    max-width: 50px;
                    min-height: 50px;
                    max-height: 50px;
                    background-color: #1A3A4D;
                    border-radius: 25px;
                    padding: 0px;
                }
            """)
            icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        else:
            icon_label.setMinimumWidth(0)
            icon_label.setMaximumWidth(0)
            icon_label.setMinimumHeight(0)
            icon_label.setMaximumHeight(0)
        
        content_layout.addWidget(icon_label)
        
        # Message label
        message_label = QLabel(message)
        message_label.setWordWrap(True)
        message_label.setStyleSheet("""
            font-size: 10pt; 
            line-height: 1.5;
            color: #E0E0E0;
        """)
        content_layout.addWidget(message_label, 1)
        
        layout.addLayout(content_layout)
        
        # Buttons layout
        button_layout = QHBoxLayout()
        button_layout.addStretch()
        
        self.yes_button = QPushButton("Yes")
        self.yes_button.clicked.connect(lambda: self.accept())
        button_layout.addWidget(self.yes_button)
        
        self.no_button = QPushButton("No")
        self.no_button.setObjectName("secondary")
        self.no_button.clicked.connect(lambda: self.reject())
        button_layout.addWidget(self.no_button)
        
        layout.addLayout(button_layout)
        
        # Set default button and focus
        self.yes_button.setDefault(True)
        self.yes_button.setFocus()
        
        # Set minimum width for better appearance
        self.setMinimumWidth(450)
    
    @staticmethod
    def question(parent, title, message):
        """Show a question dialog (Yes/No)."""
        dialog = DarkMessageBox(parent, title, message, "question")
        result = dialog.exec()
        return result == QDialog.DialogCode.Accepted
    
    @staticmethod
    def warning(parent, title, message):
        """Show a warning dialog (OK)."""
        dialog = DarkMessageBox(parent, title, message, "warning")
        dialog.no_button.hide()
        dialog.yes_button.setText("OK")
        dialog.exec()
    
    @staticmethod
    def critical(parent, title, message):
        """Show a critical error dialog (OK)."""
        dialog = DarkMessageBox(parent, title, message, "critical")
        dialog.no_button.hide()
        dialog.yes_button.setText("OK")
        dialog.exec()
    
    @staticmethod
    def information(parent, title, message):
        """Show an information dialog (OK)."""
        dialog = DarkMessageBox(parent, title, message, "information")
        dialog.no_button.hide()
        dialog.yes_button.setText("OK")
        dialog.exec()

class DXVKManagerGUI:
    def __init__(self, manager):
        self.manager = manager

        # Windows groups taskbar icons by AppUserModelID. Without setting a unique
        # one, Windows falls back to the Python interpreter's icon in the taskbar
        # even though the window icon and .exe icon are set correctly.
        if sys.platform == "win32":
            try:
                import ctypes
                app_id = "xRetr000.DXVKManager.GUI.1"
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
            except Exception:
                pass

        self.app = QApplication.instance()
        if self.app is None:
            self.app = QApplication(sys.argv)
        
        # Use Windows native style for Windows 11 look
        self.app.setStyle('windowsvista')  # Windows 11 compatible native style
        icon = QIcon(self._resource_path("icon.ico"))
        self.app.setWindowIcon(icon)

        self.window = QMainWindow()
        self.window.setWindowTitle(f"DXVK Manager v{APP_VERSION}")
        self.window.setWindowIcon(icon)
        self.window.setMinimumSize(900, 600)
        self.window.resize(1100, 720)
        self.settings = QSettings("xRetr000", "DXVK Manager")
        
        # Enable Windows 11 rounded corners and modern look
        self.window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        
        self.apply_windows11_theme()
        
        # Central widget
        central_widget = QWidget()
        self.window.setCentralWidget(central_widget)
        
        # Main layout: controls | activity log, in a user-resizable splitter
        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(16, 16, 16, 16)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(10)
        self.splitter.setStyleSheet("QSplitter::handle { background: transparent; }")
        self.splitter.addWidget(self.create_left_panel())
        self.splitter.addWidget(self.create_right_panel())
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        main_layout.addWidget(self.splitter)

        self._restore_window_state()
        self.app.aboutToQuit.connect(self._save_window_state)
        
        # Threads
        self.install_thread = None
        self.detect_thread = None
        self.current_folder = None

        self._start_update_check()

    def _start_update_check(self):
        """
        Checks GitHub for a newer release in the background and shows a banner if
        there is one. Uses a daemon thread rather than a QThread so a slow or hung
        request can never delay or crash closing the app.
        """
        self._update_signals = UpdateCheckSignals()
        self._update_signals.update_available.connect(self._show_update_banner)

        def worker():
            update = check_for_update(APP_VERSION)
            if update:
                self._update_signals.update_available.emit(update["version"], update["url"])

        threading.Thread(target=worker, name="update-check", daemon=True).start()

    def _show_update_banner(self, version, url):
        """Reveal the update notice at the top of the left panel."""
        self._update_url = url
        self.update_label.setText(
            f"<b>Update available: {version}</b> &nbsp;·&nbsp; you have v{APP_VERSION}"
        )
        self.update_banner.show()
        self.log_message(f"A new version ({version}) is available: {url}")

    def _open_update_page(self):
        webbrowser.open(getattr(self, "_update_url", None) or RELEASES_PAGE)

    def _restore_window_state(self):
        """Restore window size/position and splitter split from the previous session."""
        geometry = self.settings.value("window/geometry")
        if geometry is not None:
            self.window.restoreGeometry(geometry)
        splitter_state = self.settings.value("window/splitter")
        if splitter_state is not None:
            self.splitter.restoreState(splitter_state)
        else:
            self.splitter.setSizes([600, 400])

    def _save_window_state(self):
        self.settings.setValue("window/geometry", self.window.saveGeometry())
        self.settings.setValue("window/splitter", self.splitter.saveState())

    def apply_windows11_theme(self):
        """Apply Windows 11 native theme with system colors."""
        import winreg
        use_dark = True  # Default to dark mode
        
        try:
            # Detect Windows dark mode preference
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, 
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            use_dark = winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
            winreg.CloseKey(key)
        except (FileNotFoundError, OSError, ValueError):
            # Registry key doesn't exist (older Windows) or access denied
            # Default to dark mode
            pass
        
        if use_dark:
            # Windows 11 Dark Mode colors
            palette = QPalette()
            palette.setColor(QPalette.ColorRole.Window, QColor(32, 32, 32))
            palette.setColor(QPalette.ColorRole.WindowText, QColor(255, 255, 255))
            palette.setColor(QPalette.ColorRole.Base, QColor(25, 25, 25))
            palette.setColor(QPalette.ColorRole.AlternateBase, QColor(42, 42, 42))
            palette.setColor(QPalette.ColorRole.Text, QColor(255, 255, 255))
            palette.setColor(QPalette.ColorRole.Button, QColor(42, 42, 42))
            palette.setColor(QPalette.ColorRole.ButtonText, QColor(255, 255, 255))
            palette.setColor(QPalette.ColorRole.Highlight, QColor(0, 120, 215))  # Windows accent
            palette.setColor(QPalette.ColorRole.HighlightedText, QColor(255, 255, 255))
            self.app.setPalette(palette)
        
        # Windows 11 Fluent Design styling
        self.window.setStyleSheet("""
            QMainWindow {
                background-color: #202020;
            }
            QFrame {
                background-color: #2D2D2D;
                border-radius: 8px;
                border: none;
            }
            /* QLabel derives from QFrame — keep text labels flat, not boxed */
            QLabel {
                background: transparent;
                border: none;
                border-radius: 0;
            }
            QPushButton {
                border-radius: 6px;
                padding: 8px 16px;
                font-weight: 500;
            }
            QPushButton:hover {
                background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #3A3A3A, stop:1 #2D2D2D);
            }
            QLineEdit, QComboBox {
                border-radius: 4px;
                padding: 6px;
                border: 1px solid #404040;
            }
            QLineEdit:focus, QComboBox:focus {
                border: 2px solid #0078D4;
            }
        """)
    
    @staticmethod
    def _resource_path(relative_path):
        """Get absolute path to a resource, works for dev and for PyInstaller .exe."""
        base_path = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(base_path, relative_path)

    def create_left_panel(self):
        """Create the left control panel with tabs."""
        panel = ModernCard()
        outer_layout = QVBoxLayout(panel)
        outer_layout.setSpacing(12)
        outer_layout.setContentsMargins(20, 20, 20, 20)

        # Title
        title = QLabel("DXVK Manager")
        title_font = QFont()
        title_font.setPointSize(18)
        title_font.setBold(True)
        title.setFont(title_font)
        title.setStyleSheet("color: #FFFFFF; margin-bottom: 4px;")
        outer_layout.addWidget(title)

        # Update banner — hidden until the background check finds a newer release.
        # Styles are scoped by objectName so they don't cascade to the child QLabel.
        self.update_banner = QFrame()
        self.update_banner.setObjectName("updateBanner")
        self.update_banner.setStyleSheet("""
            QFrame#updateBanner {
                background-color: #10324A; border: 1px solid #1F6FA8; border-radius: 6px;
            }
        """)
        banner_layout = QHBoxLayout(self.update_banner)
        banner_layout.setContentsMargins(12, 6, 6, 6)
        banner_layout.setSpacing(8)

        self.update_label = QLabel()
        self.update_label.setStyleSheet("color: #CFE8FF; font-size: 9pt;")
        banner_layout.addWidget(self.update_label, 1)

        update_btn = QPushButton("View on GitHub")
        update_btn.setToolTip("Open the release page to download the new version")
        update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        update_btn.setStyleSheet("""
            QPushButton {
                background-color: #0078D4; color: white; border: none;
                padding: 5px 12px; border-radius: 4px; font-weight: 600; font-size: 9pt;
            }
            QPushButton:hover { background-color: #106EBE; }
        """)
        update_btn.clicked.connect(self._open_update_page)
        banner_layout.addWidget(update_btn)

        dismiss_btn = QPushButton("✕")
        dismiss_btn.setToolTip("Hide until next launch")
        dismiss_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        dismiss_btn.setFixedWidth(28)
        dismiss_btn.setStyleSheet("""
            QPushButton { background: transparent; color: #8FB8DA; border: none; padding: 4px; }
            QPushButton:hover { color: #FFFFFF; }
        """)
        dismiss_btn.clicked.connect(self.update_banner.hide)
        banner_layout.addWidget(dismiss_btn)

        self.update_banner.hide()
        outer_layout.addWidget(self.update_banner)

        # Tab widget
        self.left_tabs = QTabWidget()
        self.left_tabs.setStyleSheet("""
            QTabWidget::pane { border: none; background: transparent; }
            QTabBar::tab {
                background: #3A3A3A;
                color: #B0B0B0;
                padding: 7px 18px;
                border-radius: 4px;
                margin-right: 4px;
                font-size: 10pt;
                font-weight: 500;
            }
            QTabBar::tab:selected { background: #0078D4; color: #FFFFFF; }
            QTabBar::tab:hover:!selected { background: #4A4A4A; color: #FFFFFF; }
        """)
        outer_layout.addWidget(self.left_tabs)

        install_outer = QWidget()
        install_outer.setStyleSheet("background: transparent;")
        install_outer_layout = QVBoxLayout(install_outer)
        install_outer_layout.setContentsMargins(0, 0, 0, 0)
        install_outer_layout.setSpacing(0)

        install_scroll = QScrollArea()
        install_scroll.setWidgetResizable(True)
        install_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        install_scroll.setFrameShape(QFrame.Shape.NoFrame)
        install_scroll.setStyleSheet("""
            QScrollArea { border: none; background: transparent; }
            QScrollBar:vertical { background: #1A1A1A; width: 10px; border-radius: 5px; }
            QScrollBar::handle:vertical { background: #3A3A3A; border-radius: 5px; min-height: 24px; }
            QScrollBar::handle:vertical:hover { background: #4A4A4A; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
        """)

        install_tab = QWidget()
        install_tab.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(install_tab)
        layout.setSpacing(15)
        layout.setContentsMargins(0, 8, 10, 8)

        install_scroll.setWidget(install_tab)
        install_outer_layout.addWidget(install_scroll, 1)

        # Use the shared card/row helpers so Install matches Config Editor's look
        make_group = self._make_group
        row = self._add_row
        COMBO_STYLE = self._COMBO_STYLE
        layout.setSpacing(10)

        # ── Game folder card ─────────────────────────────────
        card_folder, g_folder = make_group("GAME FOLDER")

        folder_row = QHBoxLayout()
        folder_row.setSpacing(8)
        self.folder_input = QLineEdit()
        self.folder_input.setReadOnly(True)
        self.folder_input.setPlaceholderText("Click Browse to select your game folder...")
        self.folder_input.setStyleSheet("""
            QLineEdit {
                padding: 6px 8px; border: 1px solid #3A3A3A; border-radius: 5px;
                background-color: #1A1A1A; color: #FFFFFF; min-height: 22px;
            }
            QLineEdit:focus { border: 1px solid #00A2FF; }
        """)
        folder_row.addWidget(self.folder_input, 1)

        browse_btn = QPushButton("Browse...")
        browse_btn.setToolTip("Select the folder where your game is installed")
        browse_btn.setStyleSheet("""
            QPushButton {
                background-color: #0078D4; color: white; border: none;
                padding: 7px 18px; border-radius: 5px; font-weight: 600; font-size: 9.5pt;
                min-height: 22px;
            }
            QPushButton:hover { background-color: #106EBE; }
            QPushButton:pressed { background-color: #005A9E; }
        """)
        browse_btn.clicked.connect(self.browse_game_folder)
        folder_row.addWidget(browse_btn, 0)
        g_folder.addLayout(folder_row)

        # PCGamingWiki button — made prominent with brand-ish teal accent + icon
        wiki_btn = QPushButton("🌐  View on PCGamingWiki")
        wiki_btn.setToolTip("Search PCGamingWiki for this game's compatibility info, fixes, and tweaks")
        wiki_btn.setEnabled(False)
        wiki_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        wiki_btn.setStyleSheet("""
            QPushButton {
                background-color: #144D3A;
                color: #4DE8B0;
                border: 1px solid #1E8A5F;
                padding: 8px 14px;
                border-radius: 5px;
                font-weight: 700;
                font-size: 9.5pt;
                text-align: left;
            }
            QPushButton:hover:enabled {
                background-color: #1B6B4D;
                color: #6DFFCB;
                border: 1px solid #2FE49A;
            }
            QPushButton:pressed:enabled {
                background-color: #0F3A2B;
            }
            QPushButton:disabled {
                background-color: #1E1E1E;
                color: #4A4A4A;
                border: 1px solid #2E2E2E;
            }
        """)
        wiki_btn.clicked.connect(self._open_pcgamingwiki)
        self.wiki_btn = wiki_btn
        g_folder.addWidget(wiki_btn)
        layout.addWidget(card_folder)

        # ── Detection card ────────────────────────────────────
        card_detect, g_detect = make_group("DETECTION")

        self.architecture_label = QLabel("Not detected")
        self.architecture_label.setStyleSheet("""
            QLabel {
                color: #00A2FF; font-weight: 600; padding: 4px 10px;
                background-color: #1A3A4D; border-radius: 5px; min-height: 18px;
            }
        """)
        row(g_detect, "Architecture", self.architecture_label)

        self.directx_label = QLabel("Not detected")
        self.directx_label.setStyleSheet("""
            QLabel {
                color: #00A2FF; font-weight: 600; padding: 4px 10px;
                background-color: #1A3A4D; border-radius: 5px; min-height: 18px;
            }
        """)
        row(g_detect, "DirectX Version", self.directx_label)

        self.directx_combo = QComboBox()
        self.directx_combo.addItems(["Auto-detect", "Direct3D 9", "Direct3D 10", "Direct3D 11", "Direct3D 12"])
        self.directx_combo.setToolTip(
            "Manually select DirectX version if auto-detection fails.\n"
            "Direct3D 9/10/11 use DXVK; Direct3D 12 uses vkd3d-proton."
        )
        self.directx_combo.currentIndexChanged.connect(self._on_directx_override_changed)
        self.directx_combo.setStyleSheet(COMBO_STYLE)
        row(g_detect, "Override", self.directx_combo, "Use if auto-detection picks the wrong version.")
        layout.addWidget(card_detect)

        # ── Translation layer card ────────────────────────────
        # Renderer picks the translation layer (DXVK for D3D9/10/11, vkd3d-proton
        # for D3D12); Source then lists the builds available for that renderer.
        card_source, g_source = make_group("TRANSLATION LAYER")

        self.renderer_combo = QComboBox()
        self.renderer_combo.addItem("DXVK (Direct3D 9 / 10 / 11)", RENDERER_DXVK)
        self.renderer_combo.addItem("vkd3d-proton (Direct3D 12)", RENDERER_VKD3D)
        self.renderer_combo.setToolTip(
            "DXVK translates Direct3D 9/10/11 to Vulkan.\n"
            "vkd3d-proton translates Direct3D 12 to Vulkan.\n"
            "Pick the one matching your game's DirectX version."
        )
        self.renderer_combo.setStyleSheet(COMBO_STYLE)
        self.renderer_combo.currentIndexChanged.connect(self._on_renderer_changed)
        row(g_source, "Renderer", self.renderer_combo)

        self.source_combo = QComboBox()
        self.source_combo.setToolTip("Choose which build to install")
        self.source_combo.setStyleSheet(COMBO_STYLE)
        self._populate_sources(RENDERER_DXVK)
        self.source_combo.currentIndexChanged.connect(self._on_source_changed)
        row(g_source, "Source", self.source_combo)

        self.version_combo = QComboBox()
        self.version_combo.addItem("Latest", None)
        self.version_combo.setToolTip("Choose a specific version, or Latest for the newest release")
        self.version_combo.setStyleSheet(COMBO_STYLE)
        row(g_source, "Version", self.version_combo, "Loading available versions...")
        layout.addWidget(card_source)

        self._release_fetch_thread = None
        self._fetch_releases_for_source(self.source_combo.currentData())

        layout.addStretch()

        # ── Action buttons — outside the scroll area so they're always visible ──
        button_layout = QVBoxLayout()
        button_layout.setSpacing(8)
        button_layout.setContentsMargins(0, 10, 10, 0)

        self.install_btn = QPushButton("Install DXVK")
        self.install_btn.setToolTip("Downloads and installs the selected renderer's DLLs to your game folder")
        self.install_btn.setStyleSheet("""
            QPushButton {
                background-color: #0078D4; color: white; border: none;
                padding: 12px; border-radius: 6px; font-weight: 600; font-size: 11pt;
            }
            QPushButton:hover { background-color: #106EBE; }
            QPushButton:pressed { background-color: #005A9E; }
            QPushButton:disabled { background-color: #404040; color: #808080; }
        """)
        self.install_btn.clicked.connect(self.install_dxvk)
        button_layout.addWidget(self.install_btn)

        self.uninstall_btn = QPushButton("Restore Original DLLs")
        self.uninstall_btn.setToolTip("Restores the original DirectX DLLs from backup")
        self.uninstall_btn.setStyleSheet("""
            QPushButton {
                background-color: #2D2D2D; color: #C8C8C8; border: 1px solid #3A3A3A;
                padding: 9px; border-radius: 6px; font-weight: 500; font-size: 9.5pt;
            }
            QPushButton:hover { background-color: #3A3A3A; color: #FFF; }
            QPushButton:pressed { background-color: #262626; }
            QPushButton:disabled { background-color: #202020; color: #5A5A5A; }
        """)
        self.uninstall_btn.clicked.connect(self.uninstall_dxvk)
        button_layout.addWidget(self.uninstall_btn)

        backup_note = QLabel("Original DLLs are always backed up to dxvk_backup before installing.")
        backup_note.setStyleSheet("color: #6E6E6E; font-size: 8pt;")
        backup_note.setWordWrap(True)
        backup_note.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        button_layout.addWidget(backup_note)

        install_outer_layout.addLayout(button_layout, 0)

        self.left_tabs.addTab(install_outer, "Install")
        self.left_tabs.addTab(self._create_conf_tab(), "Config Editor")
        self.library_tab = self._create_library_tab()
        self.left_tabs.addTab(self.library_tab, "Library")
        self.left_tabs.currentChanged.connect(self._on_tab_changed)

        return panel

    # ── Shared modern card/row styling (used by Install and Config Editor tabs) ──
    _COMBO_STYLE = """
        QComboBox {
            padding: 5px 8px; border: 1px solid #3A3A3A; border-radius: 5px;
            background-color: #1A1A1A; color: #FFFFFF; min-height: 22px;
        }
        QComboBox:hover { border-color: #00A2FF; }
        QComboBox::drop-down { border: none; background: transparent; width: 22px; }
        QComboBox QAbstractItemView {
            background-color: #242424; color: #FFFFFF;
            selection-background-color: #0078D4; border: 1px solid #3A3A3A;
            border-radius: 4px;
        }"""
    _SPIN_STYLE = """
        QSpinBox {
            padding: 5px 8px; border: 1px solid #3A3A3A; border-radius: 5px;
            background-color: #1A1A1A; color: #FFFFFF; min-height: 22px;
        }
        QSpinBox:hover { border-color: #00A2FF; }
        QSpinBox::up-button, QSpinBox::down-button { background: transparent; border: none; width: 16px; }"""
    _CHECK_STYLE = """
        QCheckBox { color: #E0E0E0; spacing: 8px; font-size: 9.5pt; min-height: 20px; }
        QCheckBox::indicator {
            width: 16px; height: 16px; border: 2px solid #3A3A3A;
            border-radius: 4px; background-color: #1A1A1A;
        }
        QCheckBox::indicator:checked { background-color: #00A2FF; border: 2px solid #00A2FF; }
        QCheckBox::indicator:hover { border-color: #00A2FF; }
        QCheckBox::indicator:disabled { background-color: #2A2A2A; border: 2px solid #2E2E2E; }"""
    _ROW_LABEL_STYLE = "color: #B8B8B8; font-size: 9.5pt;"
    _GROUP_TITLE_STYLE = "color: #00A2FF; font-size: 8.5pt; font-weight: 700; letter-spacing: 0.5px;"

    def _make_group(self, title):
        """A flat section: small uppercase header with a hairline under it, then rows.
        Returns (section_widget, inner_layout)."""
        section = QWidget()
        section.setStyleSheet("background: transparent;")
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(0, 0, 0, 2)
        section_layout.setSpacing(6)

        header = QLabel(title)
        header.setStyleSheet(self._GROUP_TITLE_STYLE)
        section_layout.addWidget(header)

        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.HLine)
        rule.setFixedHeight(1)
        rule.setStyleSheet("QFrame { background-color: #333333; border: none; border-radius: 0; }")
        section_layout.addWidget(rule)

        grid = QVBoxLayout()
        grid.setSpacing(6)
        grid.setContentsMargins(0, 2, 0, 0)
        section_layout.addLayout(grid)
        return section, grid

    def _add_row(self, grid, label_text, widget, hint_text=None):
        """A single compact label+control row, optional one-line hint."""
        r = QHBoxLayout()
        r.setSpacing(8)
        lbl = QLabel(label_text)
        lbl.setStyleSheet(self._ROW_LABEL_STYLE)
        lbl.setFixedWidth(112)
        r.addWidget(lbl, 0)
        r.addWidget(widget, 1)
        widget.setMinimumHeight(26)
        grid.addLayout(r)
        if hint_text:
            hint = QLabel(hint_text)
            hint.setStyleSheet("color: #6E6E6E; font-size: 7.5pt;")
            hint.setWordWrap(True)
            grid.addWidget(hint)

    def _create_conf_tab(self):
        """Build the dxvk.conf editor tab — compact modern grid, scrollable."""
        COMBO_STYLE = self._COMBO_STYLE
        SPIN_STYLE = self._SPIN_STYLE
        CHECK_STYLE = self._CHECK_STYLE

        outer_tab = QWidget()
        outer_tab.setStyleSheet("background: transparent;")
        outer_layout = QVBoxLayout(outer_tab)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("""
            QScrollArea { border: none; background: transparent; }
            QScrollBar:vertical { background: #1A1A1A; width: 10px; border-radius: 5px; }
            QScrollBar::handle:vertical { background: #3A3A3A; border-radius: 5px; min-height: 24px; }
            QScrollBar::handle:vertical:hover { background: #4A4A4A; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
        """)

        tab = QWidget()
        tab.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(tab)
        layout.setSpacing(14)
        layout.setContentsMargins(0, 10, 10, 10)

        scroll.setWidget(tab)
        outer_layout.addWidget(scroll, 1)

        # Status pill
        self.conf_status = QLabel("No game folder selected.")
        self.conf_status.setStyleSheet("""
            color: #888888; font-size: 8.5pt; padding: 6px 10px;
            background-color: #1A1A1A; border-radius: 5px;
        """)
        self.conf_status.setWordWrap(True)
        layout.addWidget(self.conf_status)

        make_group = self._make_group
        row = self._add_row

        # ── Rendering group: HUD + Tear-Free ─────────────────
        card1, g1 = make_group("RENDERING")
        self.conf_hud = QComboBox()
        self.conf_hud.addItems(["Off", "FPS", "Full", "Custom"])
        self.conf_hud.setStyleSheet(COMBO_STYLE)
        self.conf_hud.currentTextChanged.connect(self._on_hud_changed)
        row(g1, "HUD Display", self.conf_hud)
        self.conf_hud_custom = QLineEdit()
        self.conf_hud_custom.setPlaceholderText("e.g. fps,frametimes,gpuload")
        self.conf_hud_custom.setStyleSheet(
            "padding:5px 8px; border:1px solid #3A3A3A; border-radius:5px; background:#1A1A1A; color:#FFF;")
        self.conf_hud_custom.setVisible(False)
        g1.addWidget(self.conf_hud_custom)

        self.conf_tearfree = QComboBox()
        self.conf_tearfree.addItems(["Auto", "On", "Off"])
        self.conf_tearfree.setStyleSheet(COMBO_STYLE)
        row(g1, "Tear-Free (VSync)", self.conf_tearfree)
        layout.addWidget(card1)

        # ── Shader compilation group ───────────────────────────
        card2, g2 = make_group("SHADER COMPILATION")
        self.conf_async = QCheckBox("Async shader compilation (GPLAsync builds only)")
        self.conf_async.setChecked(True)
        self.conf_async.setStyleSheet(CHECK_STYLE)
        g2.addWidget(self.conf_async)

        self.conf_threads = QSpinBox()
        self.conf_threads.setRange(0, 32)
        self.conf_threads.setSpecialValueText("Auto")
        self.conf_threads.setStyleSheet(SPIN_STYLE)
        row(g2, "Compiler Threads", self.conf_threads)
        layout.addWidget(card2)

        # ── Frame rate group ────────────────────────────────────
        card2b, g2b = make_group("FRAME RATE")
        self.conf_fps = QSpinBox()
        self.conf_fps.setRange(0, 999)
        self.conf_fps.setSpecialValueText("Unlimited")
        self.conf_fps.setSuffix(" fps")
        self.conf_fps.setStyleSheet(SPIN_STYLE)
        row(g2b, "Frame Rate Cap", self.conf_fps)
        layout.addWidget(card2b)

        # ── Memory group ───────────────────────────────────────
        card3, g3 = make_group("MEMORY")
        self.conf_vram = QSpinBox()
        self.conf_vram.setRange(0, 65536)
        self.conf_vram.setSingleStep(512)
        self.conf_vram.setSpecialValueText("Unlimited")
        self.conf_vram.setSuffix(" MB")
        self.conf_vram.setStyleSheet(SPIN_STYLE)
        row(g3, "Max VRAM", self.conf_vram, "Caps reported VRAM — helps GPUs with limited memory.")
        layout.addWidget(card3)

        layout.addStretch()

        # Buttons — outside the scroll area so they're always visible
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.setContentsMargins(0, 10, 10, 0)
        save_btn = QPushButton("Save Config")
        save_btn.setStyleSheet("""
            QPushButton { background:#0078D4; color:white; border:none;
                padding:9px 22px; border-radius:6px; font-weight:600; font-size:9.5pt; }
            QPushButton:hover { background:#106EBE; }
            QPushButton:pressed { background:#005A9E; }""")
        save_btn.clicked.connect(self._save_conf)
        reset_btn = QPushButton("Reset")
        reset_btn.setStyleSheet("""
            QPushButton { background:#2D2D2D; color:#C8C8C8; border:1px solid #3A3A3A;
                padding:9px 18px; border-radius:6px; font-weight:500; font-size:9.5pt; }
            QPushButton:hover { background:#3A3A3A; color:#FFF; }""")
        reset_btn.clicked.connect(self._reset_conf_defaults)
        btn_row.addWidget(save_btn)
        btn_row.addWidget(reset_btn)
        btn_row.addStretch()
        outer_layout.addLayout(btn_row, 0)

        return outer_tab

    def _on_hud_changed(self, value):
        self.conf_hud_custom.setVisible(value == "Custom")

    def _apply_conf_settings(self, settings):
        """Show the given dxvk.conf settings in the editor."""
        hud = settings["hud"]
        preset = {"": "Off", "1": "FPS", "full": "Full"}.get(hud, "Custom")
        self.conf_hud.setCurrentText(preset)
        self.conf_hud_custom.setText(hud if preset == "Custom" else "")
        self.conf_tearfree.setCurrentText(settings["tear_free"])
        self.conf_async.setChecked(settings["async"])
        self.conf_threads.setValue(settings["compiler_threads"])
        self.conf_fps.setValue(settings["frame_rate"])
        self.conf_vram.setValue(settings["max_vram"])

    def _load_conf(self, folder):
        """Show the game folder's dxvk.conf in the editor, or the defaults if it has none."""
        conf_path = os.path.join(folder, "dxvk.conf")
        settings = conf_file.DEFAULT_SETTINGS
        if os.path.exists(conf_path):
            try:
                settings = conf_file.load(conf_path)
                self.conf_status.setText(f"Loaded: {conf_path}")
                self.conf_status.setStyleSheet("color: #4CAF50; font-size: 9pt;")
            except Exception as e:
                self.conf_status.setText(f"Error reading config: {e}")
                self.conf_status.setStyleSheet("color: #E81123; font-size: 9pt;")
        else:
            self.conf_status.setText("No dxvk.conf found — will create one on save.")
            self.conf_status.setStyleSheet("color: #FFB900; font-size: 9pt;")
        self._apply_conf_settings(settings)

    def _save_conf(self):
        """Write the editor settings to dxvk.conf in the current game folder."""
        folder = self.folder_input.text()
        if not folder:
            DarkMessageBox.warning(self.window, "No Folder", "Select a game folder in the Install tab first.")
            return

        hud = {"Off": "", "FPS": "1", "Full": "full"}.get(
            self.conf_hud.currentText(), self.conf_hud_custom.text())
        settings = {
            "hud": hud,
            "tear_free": self.conf_tearfree.currentText(),
            "async": self.conf_async.isChecked(),
            "compiler_threads": self.conf_threads.value(),
            "frame_rate": self.conf_fps.value(),
            "max_vram": self.conf_vram.value(),
        }

        conf_path = os.path.join(folder, "dxvk.conf")
        try:
            conf_file.save(conf_path, settings)
            self.conf_status.setText(f"Saved: {conf_path}")
            self.conf_status.setStyleSheet("color: #4CAF50; font-size: 9pt;")
            self.log_message(f"dxvk.conf saved to {folder}")
            DarkMessageBox.information(self.window, "Saved", "dxvk.conf saved successfully!")
        except Exception as e:
            DarkMessageBox.critical(self.window, "Error", f"Could not save config:\n{e}")

    def _reset_conf_defaults(self):
        """Reset all conf fields to DXVK defaults."""
        self._apply_conf_settings(conf_file.DEFAULT_SETTINGS)

    # ── Library tab ──────────────────────────────────────────────────────────────
    _SMALL_BTN_STYLE = """
        QPushButton {
            background-color: #2D2D2D; color: #C8C8C8; border: 1px solid #3A3A3A;
            padding: 9px 14px; border-radius: 6px; font-weight: 500; font-size: 9.5pt;
        }
        QPushButton:hover { background-color: #3A3A3A; color: #FFF; }
        QPushButton:disabled { background-color: #202020; color: #5A5A5A; }"""

    def _create_library_tab(self):
        """Build the tab listing every game with DXVK or vkd3d-proton installed."""
        self._library_entries = []
        self._latest_versions = {}
        self._library_checking = False
        self._latest_signals = LatestVersionSignals()
        self._latest_signals.fetched.connect(self._on_latest_versions)

        tab = QWidget()
        tab.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)
        layout.setContentsMargins(0, 10, 10, 0)

        self.library_status = QLabel()
        self.library_status.setStyleSheet("color: #B8B8B8; font-size: 9pt;")
        self.library_status.setWordWrap(True)
        layout.addWidget(self.library_status)

        self.library_table = QTableWidget(0, 4)
        self.library_table.setHorizontalHeaderLabels(["Game", "Renderer", "Installed", "Status"])
        self.library_table.verticalHeader().hide()
        self.library_table.setShowGrid(False)
        self.library_table.setWordWrap(False)
        self.library_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.library_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.library_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.library_table.horizontalHeader()
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.library_table.setStyleSheet("""
            QTableWidget {
                background-color: #1E1E1E; color: #E0E0E0; border: 1px solid #3C3C3C;
                border-radius: 6px; font-size: 9.5pt; outline: none;
            }
            QTableWidget::item { padding: 6px 10px; border: none; }
            QTableWidget::item:selected { background-color: #0F4C7A; color: #FFFFFF; }
            QHeaderView { background-color: transparent; border-radius: 0; }
            QHeaderView::section {
                background-color: #262626; color: #9A9A9A; border: none;
                border-bottom: 1px solid #3C3C3C; padding: 7px 10px; font-size: 8.5pt;
            }
        """)
        self.library_table.itemSelectionChanged.connect(self._update_library_buttons)
        self.library_table.itemDoubleClicked.connect(lambda _item: self._open_library_game())
        layout.addWidget(self.library_table, 1)

        self.library_update_btn = QPushButton("Update")
        self.library_update_btn.setToolTip("Install the newest release from the same source")
        self.library_update_btn.setStyleSheet("""
            QPushButton { background:#0078D4; color:white; border:none;
                padding:9px 22px; border-radius:6px; font-weight:600; font-size:9.5pt; }
            QPushButton:hover { background:#106EBE; }
            QPushButton:disabled { background:#404040; color:#808080; }""")
        self.library_update_btn.clicked.connect(self._update_library_game)
        self.library_restore_btn = QPushButton("Restore")
        self.library_restore_btn.setToolTip("Put this game's original DLLs back")
        self.library_restore_btn.clicked.connect(self._restore_library_game)
        self.library_open_btn = QPushButton("Open")
        self.library_open_btn.setToolTip("Open this game in the Install and Config Editor tabs")
        self.library_open_btn.clicked.connect(self._open_library_game)
        self.library_refresh_btn = QPushButton("Refresh")
        self.library_refresh_btn.setToolTip("Reload the list and check for new releases again")
        self.library_refresh_btn.clicked.connect(self._recheck_library)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.library_update_btn)
        for btn in (self.library_restore_btn, self.library_open_btn, self.library_refresh_btn):
            btn.setStyleSheet(self._SMALL_BTN_STYLE)
            buttons.addWidget(btn)
        buttons.insertStretch(3)
        layout.addLayout(buttons)

        self._update_library_buttons()
        return tab

    def _on_tab_changed(self, index):
        if self.left_tabs.widget(index) is self.library_tab:
            self.refresh_library()

    def _recheck_library(self):
        """Forget the known release versions and look everything up again."""
        self._latest_versions = {}
        self.refresh_library()

    def refresh_library(self):
        """Reload the list from disk, then look up any release versions not known yet."""
        selected = self._selected_library_entry()
        entries, unreachable = library.load_library(
            self.manager.logger.get_logs(), self.manager.file_manager.read_manifest)
        self._library_entries = entries
        self._library_unreachable = unreachable

        self.library_table.clearSelection()  # rows may now hold different games
        self.library_table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            for column, text in enumerate([entry.name, entry.renderer_name, entry.version, ""]):
                item = QTableWidgetItem(text)
                item.setToolTip(entry.folder)
                self.library_table.setItem(row, column, item)
            if selected and (entry.folder, entry.renderer) == (selected.folder, selected.renderer):
                self.library_table.selectRow(row)
        self._show_library_status()

        unknown = {e.source for e in entries} - set(self._latest_versions)
        if unknown and not self._library_checking:
            self._library_checking = True
            self._show_library_status()

            def worker():
                self._latest_signals.fetched.emit(library.fetch_latest_versions(sorted(unknown)))

            # Daemon thread for the same reason as the update check: a hung request
            # must never delay closing the app.
            threading.Thread(target=worker, name="library-versions", daemon=True).start()

    def _on_latest_versions(self, versions):
        self._library_checking = False
        self._latest_versions.update(versions)
        self._show_library_status()

    def _library_entry_status(self, entry):
        """Returns (text, color) for the Status column."""
        latest = self._latest_versions.get(entry.source)
        if entry.missing_dlls:
            return "DLLs missing", "#FF8A80"
        if latest is None:
            return ("Checking..." if self._library_checking else "Couldn't check"), "#9A9A9A"
        if library.has_update(entry, latest):
            return f"{latest} available", "#FFB900"
        return "Up to date", "#6CCB5F"

    def _show_library_status(self):
        """Fill the Status column and the summary line above the table."""
        for row, entry in enumerate(self._library_entries):
            text, color = self._library_entry_status(entry)
            item = self.library_table.item(row, 3)
            item.setText(text)
            item.setForeground(QColor(color))
            if entry.missing_dlls:
                item.setToolTip(f"Missing: {', '.join(entry.missing_dlls)}. Use Reinstall to put them back.")

        games = len({e.folder for e in self._library_entries})
        if games:
            summary = f"{games} game{'s' if games != 1 else ''} with DXVK or vkd3d-proton installed."
        else:
            summary = "No games yet. Games you install DXVK or vkd3d-proton for will show up here."
        if self._library_unreachable:
            summary += (f" {self._library_unreachable} not shown because the game folder "
                        f"can't be found (deleted, moved or on a disconnected drive).")
        self.library_status.setText(summary)
        self._update_library_buttons()

    def _selected_library_entry(self):
        rows = self.library_table.selectionModel().selectedRows()
        if rows and rows[0].row() < len(self._library_entries):
            return self._library_entries[rows[0].row()]
        return None

    def _update_library_buttons(self):
        """Enable only the actions that make sense for the selected game."""
        entry = self._selected_library_entry()
        idle = self.install_btn.isEnabled()
        outdated = entry is not None and library.has_update(entry, self._latest_versions.get(entry.source))
        broken = entry is not None and bool(entry.missing_dlls)
        self.library_update_btn.setText("Reinstall" if broken and not outdated else "Update")
        self.library_update_btn.setEnabled(idle and (outdated or broken))
        self.library_restore_btn.setEnabled(idle and entry is not None)
        self.library_open_btn.setEnabled(idle and entry is not None)

    def _update_library_game(self):
        """Install the newest release over the selected game's current one."""
        entry = self._selected_library_entry()
        if entry is None:
            return
        latest = self._latest_versions.get(entry.source)
        # Without a newer release this is a repair, so stay on the installed version
        version = latest if library.has_update(entry, latest) else entry.version
        action = "Reinstall" if version == entry.version else "Update"
        if not DarkMessageBox.question(
            self.window,
            f"{action} {entry.renderer_name}",
            f"{action} {entry.renderer_name} for {entry.name}?\n\n"
            f"Installed: {entry.version}\n"
            f"New: {version}\n"
            f"Game Folder: {entry.folder}\n\n"
            f"Your original DLL backup is kept.\n"
            f"Make sure your game is NOT running."
        ):
            return
        self._start_installation(entry.folder, entry.architecture, entry.directx_version,
                                 entry.source, version, entry.renderer_name)

    def _restore_library_game(self):
        entry = self._selected_library_entry()
        if entry is not None:
            self._restore_folder(entry.folder)

    def _open_library_game(self):
        """Load the selected game into the Install and Config Editor tabs."""
        entry = self._selected_library_entry()
        if entry is None or not self.install_btn.isEnabled():
            return
        self.folder_input.setText(entry.folder)
        self.analyze_game_folder(entry.folder)
        self.left_tabs.setCurrentIndex(0)

    def _update_wiki_button(self, folder):
        """Enable the PCGamingWiki button, keeping its label short and fixed."""
        game_name = library.guess_game_name(folder)
        self._wiki_game_name = game_name
        self.wiki_btn.setEnabled(True)
        self.wiki_btn.setText("🌐  Search PCGamingWiki")

    def _open_pcgamingwiki(self):
        """Open PCGamingWiki search for the currently detected game name."""
        game_name = getattr(self, "_wiki_game_name", None)
        if not game_name:
            return
        query = urllib.parse.quote_plus(game_name)
        url = f"https://www.pcgamingwiki.com/w/index.php?search={query}"
        webbrowser.open(url)
        self.log_message(f"Opened PCGamingWiki search for: {game_name}")

    def _current_renderer(self):
        """Renderer key ('dxvk' or 'vkd3d-proton') currently selected in the UI."""
        return self.renderer_combo.currentData() or RENDERER_DXVK

    def _current_renderer_name(self):
        """Display name of the currently selected renderer."""
        return RENDERER_NAMES[self._current_renderer()]

    def _populate_sources(self, renderer):
        """Fill the source dropdown with the builds available for the given renderer."""
        from github_downloader import get_sources_for_renderer
        self.source_combo.blockSignals(True)
        self.source_combo.clear()
        for source_key, source_name in get_sources_for_renderer(renderer):
            self.source_combo.addItem(source_name, source_key)
        self.source_combo.blockSignals(False)

    def _on_renderer_changed(self, index):
        """Swap the source list and version list when the renderer is switched."""
        renderer = self._current_renderer()
        self._populate_sources(renderer)
        self._fetch_releases_for_source(self.source_combo.currentData())
        if hasattr(self, "install_btn"):
            self.install_btn.setText(f"Install {self._current_renderer_name()}")

    def _on_directx_override_changed(self, index):
        """Keep the renderer in step with a manual DirectX override."""
        text = self.directx_combo.currentText()
        if text == "Direct3D 12":
            self._select_renderer(RENDERER_VKD3D)
        elif text != "Auto-detect":
            self._select_renderer(RENDERER_DXVK)

    def _select_renderer(self, renderer):
        """Programmatically select a renderer (no-op if already selected)."""
        idx = self.renderer_combo.findData(renderer)
        if idx >= 0 and idx != self.renderer_combo.currentIndex():
            self.renderer_combo.setCurrentIndex(idx)

    def _suggest_renderer_from_detection(self, directx_text):
        """After detection, pre-select vkd3d-proton for D3D12-only games, DXVK otherwise."""
        if directx_text in ("Not detected", "Analyzing...", "Error"):
            return
        if self.directx_combo.currentText() != "Auto-detect":
            return  # user override wins
        versions = [v.strip() for v in directx_text.split(",")]
        non_d3d12 = [v for v in versions if v != "Direct3D 12"]
        if "Direct3D 12" in versions and not non_d3d12:
            self._select_renderer(RENDERER_VKD3D)
            self.log_message("Direct3D 12 detected: switched renderer to vkd3d-proton.")
        elif non_d3d12:
            self._select_renderer(RENDERER_DXVK)

    def _on_source_changed(self, index):
        """Re-fetch the version list when the source is switched."""
        source_key = self.source_combo.currentData()
        self._fetch_releases_for_source(source_key)

    def _fetch_releases_for_source(self, source_key):
        """Kick off a background fetch of recent releases for the given source."""
        self.version_combo.blockSignals(True)
        self.version_combo.clear()
        self.version_combo.addItem("Latest", None)
        self.version_combo.addItem("Loading versions...", None)
        loading_item = self.version_combo.model().item(1)
        if loading_item is not None:
            loading_item.setEnabled(False)
        self.version_combo.blockSignals(False)

        if self._release_fetch_thread and self._release_fetch_thread.isRunning():
            self._release_fetch_thread.requestInterruption()
            self._release_fetch_thread.wait()

        self._release_fetch_thread = ReleaseFetchThread(source_key, limit=10)
        self._release_fetch_thread.releases_signal.connect(self._on_releases_fetched)
        self._release_fetch_thread.error_signal.connect(self._on_releases_fetch_error)
        self._release_fetch_thread.start()

    def _on_releases_fetched(self, releases):
        """Populate the version dropdown once the release list arrives."""
        self.version_combo.blockSignals(True)
        self.version_combo.clear()
        self.version_combo.addItem("Latest", None)
        for r in releases:
            self.version_combo.addItem(r["name"], r["tag_name"])
        self.version_combo.blockSignals(False)
        self.log_message(f"Loaded {len(releases)} available {self._current_renderer_name()} version(s).")

    def _on_releases_fetch_error(self, error_message):
        """Fall back to just 'Latest' if the version list couldn't be fetched."""
        self.version_combo.blockSignals(True)
        self.version_combo.clear()
        self.version_combo.addItem("Latest", None)
        self.version_combo.blockSignals(False)
        self.log_message(f"Could not load version list ({error_message}). You can still install the latest version.")

    def create_right_panel(self):
        """Create the right log panel."""
        panel = ModernCard()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)
        
        # Title
        log_title = QLabel("ACTIVITY LOG")
        log_title.setStyleSheet(self._GROUP_TITLE_STYLE)
        layout.addWidget(log_title)
        
        # Log text area
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setStyleSheet("""
            QTextEdit {
                background-color: #1E1E1E;
                color: #D4D4D4;
                border: 1px solid #3C3C3C;
                border-radius: 6px;
                padding: 10px;
                font-family: 'Consolas', 'Courier New', monospace;
                font-size: 10pt;
            }
        """)
        layout.addWidget(self.log_text)
        
        return panel
    
    def browse_game_folder(self):
        """Open folder dialog to select Windows game folder."""
        # Start in common game locations
        common_paths = [
            os.path.expanduser("~\\Documents"),
            "C:\\Program Files",
            "C:\\Program Files (x86)",
            "C:\\Games",
            "D:\\Games",
            "E:\\Games",
        ]
        
        start_path = ""
        for path in common_paths:
            if os.path.exists(path):
                start_path = path
                break
        
        folder = QFileDialog.getExistingDirectory(
            self.window, 
            "Select Game Folder\n(Choose the folder containing your game's .exe file)",
            start_path,
            QFileDialog.Option.ShowDirsOnly
        )
        if folder:
            self.folder_input.setText(folder)
            self.analyze_game_folder(folder)
    
    def analyze_game_folder(self, folder):
        """Analyze the selected game folder."""
        self.current_folder = folder  # Store for use after exe picker
        self._load_conf(folder)  # Refresh the Config Editor tab for this folder
        self._update_wiki_button(folder)

        # Reset detection
        self.architecture_label.setText("Analyzing...")
        self.directx_label.setText("Analyzing...")
        
        # Stop previous detection thread if running
        if self.detect_thread and self.detect_thread.isRunning():
            self.detect_thread.requestInterruption()
            self.detect_thread.wait()
        
        # Start new detection thread
        self.detect_thread = DetectionThread(folder)
        self.detect_thread.detected_signal.connect(self.on_detection_complete)
        self.detect_thread.log_signal.connect(self.log_message)
        self.detect_thread.exe_picker_signal.connect(self.show_exe_picker)
        self.detect_thread.start()
    
    def on_detection_complete(self, architecture, directx):
        """Handle detection results."""
        self.architecture_label.setText(architecture)
        self.directx_label.setText(directx)
        self._suggest_renderer_from_detection(directx)

    def show_exe_picker(self, exe_files):
        """Show a dialog to let the user pick the correct .exe when multiple are found."""
        from PyQt6.QtWidgets import QDialog, QVBoxLayout, QLabel, QListWidget, QPushButton, QHBoxLayout

        dialog = QDialog(self.window)
        dialog.setWindowTitle("Select Game Executable")
        dialog.setModal(True)
        dialog.setMinimumWidth(420)
        dialog.setStyleSheet("""
            QDialog { background-color: #202020; color: #FFFFFF; }
            QLabel { color: #E0E0E0; }
            QListWidget {
                background-color: #1E1E1E;
                color: #FFFFFF;
                border: 1px solid #404040;
                border-radius: 4px;
                padding: 4px;
                font-family: 'Consolas', monospace;
                font-size: 10pt;
            }
            QListWidget::item:selected { background-color: #0078D4; }
            QListWidget::item:hover { background-color: #2A2A2A; }
            QPushButton {
                background-color: #0078D4; color: white;
                border: none; padding: 8px 20px;
                border-radius: 4px; font-weight: 600;
            }
            QPushButton:hover { background-color: #106EBE; }
            QPushButton#secondary {
                background-color: #5A5A5A;
            }
            QPushButton#secondary:hover { background-color: #6A6A6A; }
        """)

        layout = QVBoxLayout(dialog)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        info_label = QLabel("Multiple .exe files found.\nSelect the main game executable:")
        info_label.setStyleSheet("font-size: 10pt; color: #E0E0E0;")
        layout.addWidget(info_label)

        list_widget = QListWidget()
        for exe_path in exe_files:
            size_kb = os.path.getsize(exe_path) // 1024
            list_widget.addItem(f"{os.path.basename(exe_path)}  ({size_kb:,} KB)")
        list_widget.setCurrentRow(0)
        layout.addWidget(list_widget)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setObjectName("secondary")
        cancel_btn.clicked.connect(dialog.reject)
        btn_layout.addWidget(cancel_btn)
        confirm_btn = QPushButton("Use Selected")
        confirm_btn.clicked.connect(dialog.accept)
        btn_layout.addWidget(confirm_btn)
        layout.addLayout(btn_layout)

        if dialog.exec() == QDialog.DialogCode.Accepted:
            selected_index = list_widget.currentRow()
            chosen_exe = exe_files[selected_index]
            self.log_message(f"Selected: {os.path.basename(chosen_exe)}")
            self.run_detection_with_exe(chosen_exe)
        else:
            self.architecture_label.setText("Not detected")
            self.directx_label.setText("Not detected")
            self.log_message("Exe selection cancelled.")

    def run_detection_with_exe(self, exe_path):
        """Run architecture detection on a specific exe the user picked."""
        try:
            from exe_analyzer import get_exe_architecture, detect_directx_details
            arch = get_exe_architecture(exe_path)
            self.log_message(f"Architecture detected: {arch}")

            folder = os.path.dirname(exe_path)
            dx_info = detect_directx_details(folder, exe_path)
            dx_versions = dx_info["versions"]
            if dx_versions and dx_versions[0] != "Unknown":
                dx_text = ", ".join(dx_versions)
                self.log_message(f"DirectX versions detected: {dx_text} (via {dx_info['method']})")
            else:
                dx_text = "Not detected"
                self.log_message("DirectX version not detected. Use the Override dropdown to pick one.")

            self.on_detection_complete(arch, dx_text)
        except Exception as e:
            self.log_message(f"Error during analysis: {str(e)}")
            self.architecture_label.setText("Error")
            self.directx_label.setText("Error")

    def install_dxvk(self):
        """Start DXVK / vkd3d-proton installation with confirmation."""
        folder = self.folder_input.text()
        if not folder:
            DarkMessageBox.warning(
                self.window, 
                "No Game Selected", 
                "Please select a game folder first.\n\n"
                "Click 'Browse...' to choose the folder containing your game's .exe file."
            )
            return
        
        architecture = self.architecture_label.text()
        if architecture in ["Not detected", "Unknown", "Error", "Analyzing..."]:
            if not DarkMessageBox.question(
                self.window, 
                "Architecture Not Detected", 
                "Could not detect if your game is 32-bit or 64-bit.\n\n"
                "Installation may fail. Do you want to continue anyway?\n\n"
                "Tip: Make sure you selected the folder containing the game's main .exe file."
            ):
                return
        
        renderer = self._current_renderer()
        renderer_name = self._current_renderer_name()

        # Determine DirectX version. vkd3d-proton only ever targets D3D12; for DXVK,
        # skip a detected D3D12 entry so a game shipping both d3d11.dll and d3d12.dll
        # still resolves to the D3D11 DLL set.
        if self.directx_combo.currentText() != "Auto-detect":
            directx_version = self.directx_combo.currentText()
        elif renderer == RENDERER_VKD3D:
            directx_version = "Direct3D 12"
        else:
            directx_text = self.directx_label.text()
            if directx_text != "Not detected" and directx_text != "Analyzing...":
                detected = [v.strip() for v in directx_text.split(",") if v.strip() != "Direct3D 12"]
                directx_version = detected[0] if detected else "Unknown"
            else:
                directx_version = "Unknown"

        # Refuse an obvious renderer/DirectX mismatch before doing any work
        if renderer == RENDERER_VKD3D and directx_version != "Direct3D 12":
            DarkMessageBox.warning(
                self.window,
                "Renderer Mismatch",
                f"vkd3d-proton only supports Direct3D 12 games, but the DirectX version "
                f"is set to {directx_version}.\n\n"
                f"Switch the renderer to DXVK, or set the override to Direct3D 12."
            )
            return
        if renderer == RENDERER_DXVK and directx_version == "Direct3D 12":
            DarkMessageBox.warning(
                self.window,
                "Renderer Mismatch",
                "DXVK does not support Direct3D 12.\n\n"
                "Switch the renderer to vkd3d-proton to install a D3D12 translation layer."
            )
            return
        if renderer == RENDERER_DXVK and directx_version == "Unknown" \
                and "Direct3D 12" in self.directx_label.text():
            if not DarkMessageBox.question(
                self.window,
                "Direct3D 12 Game Detected",
                "Only d3d12.dll was found in this game folder, which suggests a Direct3D 12 game.\n\n"
                "DXVK does not support Direct3D 12 — you probably want the vkd3d-proton renderer.\n\n"
                "Install DXVK anyway?"
            ):
                return

        # Determine source and version
        source_key = self.source_combo.currentData()
        source_label = self.source_combo.currentText()
        version_tag = self.version_combo.currentData()
        version_label = self.version_combo.currentText()

        # Show confirmation dialog with details
        confirm_msg = (
            f"Ready to install {renderer_name} for:\n\n"
            f"Game Folder: {folder}\n"
            f"Architecture: {architecture}\n"
            f"DirectX Version: {directx_version}\n"
            f"Renderer: {renderer_name}\n"
            f"Source: {source_label}\n"
            f"Version: {version_label}\n\n"
            f"This will:\n"
            f"• Download {renderer_name} ({version_label}) from {source_label}\n"
            f"• Create a backup of existing DLLs\n"
            f"• Install {renderer_name} DLLs to your game folder\n\n"
            f"Make sure your game is NOT running.\n\n"
            f"Continue with installation?"
        )
        
        if not DarkMessageBox.question(
            self.window,
            "Confirm Installation",
            confirm_msg
        ):
            return
        
        self._start_installation(folder, architecture, directx_version, source_key, version_tag, renderer_name)

    def _start_installation(self, folder, architecture, directx_version, source_key, version_tag, renderer_name):
        """Run an installation in the background; used by the Install and Library tabs."""
        # Disable buttons
        self.install_btn.setEnabled(False)
        self.uninstall_btn.setEnabled(False)
        self.install_btn.setText("Installing...")
        self._update_library_buttons()
        
        # Stop previous thread if running
        if self.install_thread and self.install_thread.isRunning():
            self.install_thread.requestInterruption()
            self.install_thread.wait()
        
        # Start installation thread
        self.install_thread = InstallationThread(
            self.manager, folder, architecture, directx_version, True,  # always back up
            source=source_key, version=version_tag, renderer_name=renderer_name
        )
        self.install_thread.log_signal.connect(self.log_message)
        self.install_thread.finished_signal.connect(self.on_installation_finished)
        self.install_thread.start()
    
    def on_installation_finished(self, success, message):
        """Handle installation completion."""
        self.install_btn.setEnabled(True)
        self.uninstall_btn.setEnabled(True)
        self.install_btn.setText(f"Install {self._current_renderer_name()}")
        self.refresh_library()

        renderer_name = self.install_thread.renderer_name
        if success:
            DarkMessageBox.information(
                self.window,
                "Installation Complete!",
                f"{message}\n\n"
                f"✓ {renderer_name} has been installed successfully\n"
                f"✓ Original DLLs backed up to 'dxvk_backup' folder\n\n"
                f"You can now launch your game.\n"
                f"{renderer_name} should improve graphics performance!"
            )
        else:
            DarkMessageBox.critical(
                self.window, 
                "Installation Failed", 
                f"{message}\n\n"
                f"Common causes:\n"
                f"• Game folder requires administrator privileges\n"
                f"• Game is currently running (close it first)\n"
                f"• Antivirus blocking the installation\n"
                f"• No internet connection\n\n"
                f"Check the Activity Log below for detailed error information."
            )

    def uninstall_dxvk(self):
        """Uninstall DXVK."""
        folder = self.folder_input.text()
        if not folder:
            DarkMessageBox.critical(self.window, "Error", "Please select a game folder first.")
            return
        self._restore_folder(folder)

    def _restore_folder(self, folder):
        """Remove everything installed in folder and put the original DLLs back, after asking."""
        if not DarkMessageBox.question(
            self.window,
            "Confirm Uninstall",
            f"Remove DXVK and vkd3d-proton from this game and restore the original DLLs?\n\n"
            f"Game Folder: {folder}\n\n"
            f"Make sure your game is NOT running."
        ):
            return
        
        self.log_message(f"Starting uninstallation for: {folder}")
        self.log_message("")
        
        # Capture print statements and errors
        stdout_capture = io.StringIO()
        stderr_capture = io.StringIO()
        
        try:
            with redirect_stdout(stdout_capture), redirect_stderr(stderr_capture):
                success = self.manager.uninstall_dxvk(folder)
            self.refresh_library()
            
            # Emit captured stdout
            stdout_output = stdout_capture.getvalue()
            if stdout_output:
                for line in stdout_output.strip().split('\n'):
                    if line.strip():
                        self.log_message(line)
            
            # Emit captured stderr
            stderr_output = stderr_capture.getvalue()
            if stderr_output:
                self.log_message("")
                self.log_message("Errors/Warnings:")
                for line in stderr_output.strip().split('\n'):
                    if line.strip():
                        self.log_message(f"  {line}")
            
            if success:
                self.log_message("")
                self.log_message("✓ DXVK uninstalled successfully!")
                DarkMessageBox.information(
                    self.window, 
                    "Success", 
                    "DXVK uninstalled successfully!\nOriginal DLL files have been restored."
                )
            else:
                self.log_message("")
                self.log_message("✗ DXVK uninstallation failed or no backup found.")
                DarkMessageBox.warning(
                    self.window,
                    "Warning",
                    "Uninstallation failed or no backup found.\n\n"
                    "The backup folder may not exist, or there may have been an error during restoration."
                )
        except Exception as e:
            import traceback
            error_msg = str(e)
            error_trace = traceback.format_exc()
            self.log_message("")
            self.log_message(f"✗ Error during uninstallation: {error_msg}")
            self.log_message("")
            self.log_message("Full error traceback:")
            for line in error_trace.split('\n'):
                if line.strip():
                    self.log_message(f"  {line}")
            DarkMessageBox.critical(self.window, "Error", f"Uninstallation error:\n{error_msg}")

    def log_message(self, message):
        """Add a message to the log."""
        self.log_text.append(message)
        # Auto-scroll to bottom
        scrollbar = self.log_text.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def run(self):
        """Start the GUI application."""
        self.window.show()
        return self.app.exec()