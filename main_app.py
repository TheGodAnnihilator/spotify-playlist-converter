"""
Main GUI Application for Spotify Playlist Converter
Final version with absolutely no f-strings and complete error handling
"""
import sys
import os
import traceback
import logging
from typing import Optional, List
from pathlib import Path

# Add current directory to Python path to ensure imports work
current_dir = Path(__file__).parent.absolute()
sys.path.insert(0, str(current_dir))

try:
    from PyQt5.QtWidgets import (
        QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, 
        QLineEdit, QTextEdit, QLabel, QComboBox, QProgressBar, 
        QSplitter, QMessageBox, QDialog, QDialogButtonBox, QFormLayout,
        QSpacerItem, QSizePolicy, QFrame, QInputDialog
    )
    from PyQt5.QtCore import Qt, QThread, pyqtSignal, QTimer
    from PyQt5.QtGui import QFont, QPalette, QColor
except ImportError as e:
    print("PyQt5 import error: " + str(e))
    print("Installing PyQt5...")
    import subprocess
    subprocess.run([sys.executable, '-m', 'pip', 'install', '--user', 'PyQt5>=5.15.0'])
    from PyQt5.QtWidgets import (
        QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, 
        QLineEdit, QTextEdit, QLabel, QComboBox, QProgressBar, 
        QSplitter, QMessageBox, QDialog, QDialogButtonBox, QFormLayout,
        QSpacerItem, QSizePolicy, QFrame, QInputDialog
    )
    from PyQt5.QtCore import Qt, QThread, pyqtSignal, QTimer
    from PyQt5.QtGui import QFont, QPalette, QColor

# Import our modules with error handling
try:
    from config import Config
    from database import DatabaseManager
    from error_handling import RobustErrorHandler, ProgressTracker, SystemMonitor
    from spotify_manager import SpotifyManager
    from extractors import SourceExtractorFactory, TrackInfo
except ImportError as e:
    print("Import error: " + str(e))
    print("Please ensure all required files are in the same directory:")
    print("- config.py")
    print("- database.py") 
    print("- error_handling.py")
    print("- spotify_manager.py")
    print("- extractors.py")
    sys.exit(1)

# Set up logging
logger = logging.getLogger(__name__)

class CredentialsDialog(QDialog):
    """Dialog for entering Spotify API credentials"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Spotify API Credentials")
        self.setModal(True)
        self.setFixedSize(500, 300)

        # Apply dark theme with string concatenation (no f-strings)
        bg_color = Config.COLORS['background']
        text_color = Config.COLORS['text_primary'] 
        accent_color = Config.COLORS['secondary_accent']
        primary_color = Config.COLORS['primary_accent']

        style_sheet = (
            "QDialog { background-color: " + bg_color + "; color: " + text_color + "; } " +
            "QLabel { color: " + text_color + "; font-size: 12px; } " +
            "QLineEdit { background-color: " + accent_color + "; color: " + text_color + "; " +
            "border: 1px solid " + primary_color + "; padding: 8px; border-radius: 4px; } " +
            "QPushButton { background-color: " + primary_color + "; color: white; border: none; " +
            "padding: 10px; border-radius: 4px; font-weight: bold; } " +
            "QPushButton:hover { background-color: #1ed760; }"
        )
        self.setStyleSheet(style_sheet)

        layout = QVBoxLayout(self)

        # Instructions
        instructions_text = (
            "Enter your Spotify API credentials. You can get these from:\n"
            "https://developer.spotify.com/dashboard\n\n"
            "Create an app and copy the Client ID and Client Secret."
        )
        instructions = QLabel(instructions_text)
        instructions.setWordWrap(True)
        layout.addWidget(instructions)

        # Form
        form_layout = QFormLayout()

        self.client_id_input = QLineEdit()
        self.client_id_input.setPlaceholderText("Your Spotify Client ID")
        form_layout.addRow("Client ID:", self.client_id_input)

        self.client_secret_input = QLineEdit()
        self.client_secret_input.setPlaceholderText("Your Spotify Client Secret")
        self.client_secret_input.setEchoMode(QLineEdit.Password)
        form_layout.addRow("Client Secret:", self.client_secret_input)

        layout.addLayout(form_layout)

        # Buttons
        button_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        # Load existing credentials if available
        self.client_id_input.setText(Config.SPOTIFY_CONFIG.get('client_id', ''))
        self.client_secret_input.setText(Config.SPOTIFY_CONFIG.get('client_secret', ''))

    def get_credentials(self):
        """Get entered credentials"""
        return self.client_id_input.text().strip(), self.client_secret_input.text().strip()

class ConversionWorker(QThread):
    """Worker thread for playlist conversion to prevent GUI freezing"""

    progress_updated = pyqtSignal(dict)
    status_updated = pyqtSignal(str)
    finished = pyqtSignal(bool, str)

    def __init__(self, spotify_manager, tracks, playlist_name):
        super().__init__()
        self.spotify_manager = spotify_manager
        self.tracks = tracks
        self.playlist_name = playlist_name
        self._stop_requested = False

    def stop(self):
        """Request worker to stop"""
        self._stop_requested = True

    def run(self):
        """Run the conversion process"""
        try:
            # Create playlist
            status_msg = "Creating Spotify playlist: " + str(self.playlist_name)
            self.status_updated.emit(status_msg)

            description = "Converted playlist created on " + str(Config.APP_CONFIG['version'])
            success, playlist_id = self.spotify_manager.create_playlist(self.playlist_name, description)

            if not success:
                error_msg = "Failed to create playlist: " + str(playlist_id)
                self.finished.emit(False, error_msg)
                return

            # Convert tracks
            matched_uris = []
            failed_tracks = []
            total_tracks = len(self.tracks)

            for i, track in enumerate(self.tracks):
                if self._stop_requested:
                    self.finished.emit(False, "Conversion cancelled by user")
                    return

                status_msg = "Processing: " + str(track.artist) + " - " + str(track.title)
                self.status_updated.emit(status_msg)

                try:
                    match = self.spotify_manager.search_track(
                        track.title, 
                        track.artist, 
                        getattr(track, 'album', None)
                    )

                    if match and match['confidence'] >= Config.ERROR_CONFIG['match_threshold']:
                        matched_uris.append(match['uri'])
                        confidence_str = "{:.2f}".format(match['confidence'])
                        success_msg = ("✓ Matched: " + str(track.artist) + " - " + str(track.title) + 
                                     " (Confidence: " + confidence_str + ")")
                        self.status_updated.emit(success_msg)
                    else:
                        failed_tracks.append(track)
                        fail_msg = "✗ No match: " + str(track.artist) + " - " + str(track.title)
                        self.status_updated.emit(fail_msg)

                    # Update progress
                    progress = {
                        'current': i + 1,
                        'total': total_tracks,
                        'percentage': ((i + 1) / total_tracks) * 100,
                        'matched': len(matched_uris),
                        'failed': len(failed_tracks)
                    }
                    self.progress_updated.emit(progress)

                except Exception as e:
                    failed_tracks.append(track)
                    error_msg = ("✗ Error processing " + str(track.artist) + " - " + 
                               str(track.title) + ": " + str(e))
                    self.status_updated.emit(error_msg)
                    logger.error("Error processing track: " + str(e))

            # Add matched tracks to playlist
            if matched_uris:
                add_msg = "Adding " + str(len(matched_uris)) + " tracks to playlist..."
                self.status_updated.emit(add_msg)

                def progress_callback(batch_progress):
                    batch_msg = ("Adding batch " + str(batch_progress['batch']) + "/" + 
                               str(batch_progress['total_batches']) + "...")
                    self.status_updated.emit(batch_msg)

                added, failed_adds, failed_uris = self.spotify_manager.add_tracks_to_playlist(
                    playlist_id, matched_uris, progress_callback
                )

                success_msg = ("Conversion completed!\n\n" +
                             "Total tracks processed: " + str(total_tracks) + "\n" +
                             "Successfully matched: " + str(len(matched_uris)) + "\n" +
                             "Successfully added: " + str(added) + "\n" +
                             "Failed to match: " + str(len(failed_tracks)) + "\n" +
                             "Failed to add: " + str(failed_adds))

                self.finished.emit(True, success_msg)
            else:
                self.finished.emit(False, "No tracks were successfully matched")

        except Exception as e:
            error_msg = "Conversion failed: " + str(e)
            logger.error("Conversion error: " + str(e) + "\n" + traceback.format_exc())
            self.finished.emit(False, error_msg)

class PlaylistConverterApp(QWidget):
    """Main application window"""

    def __init__(self):
        super().__init__()

        # Initialize configuration
        if not Config.initialize():
            QMessageBox.critical(None, "Initialization Error", 
                               "Failed to initialize application configuration.")
            sys.exit(1)

        # Initialize core services
        try:
            self.db_manager = DatabaseManager()
            self.error_handler = RobustErrorHandler(self.db_manager)
            self.spotify_manager = SpotifyManager(self.db_manager, self.error_handler)
        except Exception as e:
            error_msg = "Failed to initialize core services: " + str(e)
            QMessageBox.critical(None, "Service Initialization Error", error_msg)
            sys.exit(1)

        # Application state
        self.tracks = []
        self.current_platform = 'youtube_music'
        self.conversion_worker = None

        # Setup UI
        self.init_ui()
        self.setup_styling()

        # Setup periodic system monitoring
        self.system_timer = QTimer()
        self.system_timer.timeout.connect(self.check_system_health)
        self.system_timer.start(30000)  # Check every 30 seconds

        logger.info("Application initialized successfully")

    def init_ui(self):
        """Initialize the user interface"""
        app_title = Config.APP_CONFIG['app_name'] + " v" + Config.APP_CONFIG['version']
        self.setWindowTitle(app_title)
        self.setMinimumSize(800, 600)
        self.resize(1000, 700)

        # Main layout
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(10)

        # Header
        header_widget = self.create_header()
        main_layout.addWidget(header_widget)

        # Content area with splitter
        splitter = QSplitter(Qt.Horizontal)

        # Left panel - Source
        left_panel = self.create_source_panel()
        splitter.addWidget(left_panel)

        # Right panel - Target
        right_panel = self.create_target_panel()
        splitter.addWidget(right_panel)

        # Set splitter proportions
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)

        main_layout.addWidget(splitter)

        # Status bar
        status_bar = self.create_status_bar()
        main_layout.addWidget(status_bar)

    def create_header(self):
        """Create header with title and platform selector"""
        header = QWidget()
        layout = QHBoxLayout(header)
        layout.setContentsMargins(0, 0, 0, 10)

        # Title
        title_label = QLabel(Config.APP_CONFIG['app_name'])
        title_label.setFont(QFont("Arial", 18, QFont.Bold))
        layout.addWidget(title_label)

        layout.addStretch()

        # Platform selector
        layout.addWidget(QLabel("Source Platform:"))
        self.platform_combo = QComboBox()
        self.platform_combo.addItems(["YouTube Music", "Apple Music"])
        self.platform_combo.currentTextChanged.connect(self.on_platform_changed)
        layout.addWidget(self.platform_combo)

        return header

    def create_source_panel(self):
        """Create source panel for playlist input"""
        panel = QFrame()
        panel.setFrameStyle(QFrame.StyledPanel)
        layout = QVBoxLayout(panel)

        # Panel title
        title = QLabel("Source Playlist")
        title.setFont(QFont("Arial", 14, QFont.Bold))
        layout.addWidget(title)

        # URL input
        layout.addWidget(QLabel("Playlist URL:"))
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("Enter YouTube Music or Apple Music playlist URL...")
        layout.addWidget(self.url_input)

        # Fetch button
        self.fetch_button = QPushButton("Fetch Tracks")
        self.fetch_button.clicked.connect(self.fetch_tracks)
        layout.addWidget(self.fetch_button)

        # Separator
        layout.addWidget(QLabel("OR"))

        # Text input
        layout.addWidget(QLabel("Paste track list (Artist - Title format):"))
        self.text_input = QTextEdit()
        placeholder_text = ("Paste your tracks here, one per line:\n" +
                          "Artist - Title\n" +
                          "Another Artist - Another Title\n" +
                          "...")
        self.text_input.setPlaceholderText(placeholder_text)
        self.text_input.setMaximumHeight(150)
        layout.addWidget(self.text_input)

        # Parse text button
        self.parse_button = QPushButton("Parse Text")
        self.parse_button.clicked.connect(self.parse_text_tracks)
        layout.addWidget(self.parse_button)

        layout.addStretch()
        return panel

    def create_target_panel(self):
        """Create target panel for Spotify operations"""
        panel = QFrame()
        panel.setFrameStyle(QFrame.StyledPanel)
        layout = QVBoxLayout(panel)

        # Panel title
        title = QLabel("Target: Spotify")
        title.setFont(QFont("Arial", 14, QFont.Bold))
        layout.addWidget(title)

        # Authentication section
        auth_layout = QHBoxLayout()
        self.auth_button = QPushButton("Setup Spotify Credentials")
        self.auth_button.clicked.connect(self.setup_credentials)
        auth_layout.addWidget(self.auth_button)

        self.login_button = QPushButton("Login to Spotify")
        self.login_button.clicked.connect(self.login_spotify)
        self.login_button.setEnabled(False)
        auth_layout.addWidget(self.login_button)

        layout.addLayout(auth_layout)

        # Convert button
        self.convert_button = QPushButton("Create Playlist & Convert Tracks")
        self.convert_button.clicked.connect(self.start_conversion)
        self.convert_button.setEnabled(False)
        layout.addWidget(self.convert_button)

        # Progress section
        layout.addWidget(QLabel("Progress:"))
        self.progress_bar = QProgressBar()
        layout.addWidget(self.progress_bar)

        # Status output
        layout.addWidget(QLabel("Status & Results:"))
        self.status_text = QTextEdit()
        self.status_text.setReadOnly(True)
        layout.addWidget(self.status_text)

        return panel

    def create_status_bar(self):
        """Create status bar with system info"""
        status_bar = QWidget()
        layout = QHBoxLayout(status_bar)
        layout.setContentsMargins(0, 5, 0, 0)

        self.status_label = QLabel("Ready")
        layout.addWidget(self.status_label)

        layout.addStretch()

        self.system_label = QLabel("")
        layout.addWidget(self.system_label)

        return status_bar

    def setup_styling(self):
        """Apply dark theme styling with string concatenation"""
        bg_color = Config.COLORS['background']
        text_primary = Config.COLORS['text_primary'] 
        text_secondary = Config.COLORS['text_secondary']
        accent_color = Config.COLORS['secondary_accent']
        primary_color = Config.COLORS['primary_accent']

        style_sheet = (
            "QWidget { background-color: " + bg_color + "; color: " + text_primary + "; font-family: Arial, sans-serif; } " +
            "QFrame { background-color: " + accent_color + "; border-radius: 8px; padding: 10px; } " +
            "QLabel { color: " + text_primary + "; } " +
            "QLineEdit, QTextEdit, QComboBox { background-color: " + bg_color + "; border: 2px solid " + accent_color + "; " +
            "color: " + text_primary + "; padding: 8px; border-radius: 4px; font-size: 12px; } " +
            "QLineEdit:focus, QTextEdit:focus, QComboBox:focus { border-color: " + primary_color + "; } " +
            "QPushButton { background-color: " + primary_color + "; color: white; border: none; " +
            "padding: 12px 24px; border-radius: 6px; font-weight: bold; font-size: 12px; } " +
            "QPushButton:hover { background-color: #1ed760; } " +
            "QPushButton:pressed { background-color: #1aa84c; } " +
            "QPushButton:disabled { background-color: " + accent_color + "; color: " + text_secondary + "; } " +
            "QProgressBar { border: 2px solid " + accent_color + "; border-radius: 4px; text-align: center; color: " + text_primary + "; } " +
            "QProgressBar::chunk { background-color: " + primary_color + "; border-radius: 2px; }"
        )
        self.setStyleSheet(style_sheet)

    def on_platform_changed(self, platform_text):
        """Handle platform selection change"""
        if "YouTube" in platform_text:
            self.current_platform = 'youtube_music'
        else:
            self.current_platform = 'apple_music'

        # Update placeholder text
        if self.current_platform == 'youtube_music':
            placeholder = "Enter YouTube Music playlist URL..."
        else:
            placeholder = "Enter Apple Music playlist URL..."

        self.url_input.setPlaceholderText(placeholder)
        logger.info("Platform changed to: " + self.current_platform)

    def setup_credentials(self):
        """Setup Spotify API credentials"""
        dialog = CredentialsDialog(self)

        if dialog.exec_() == QDialog.Accepted:
            client_id, client_secret = dialog.get_credentials()

            if not client_id or not client_secret:
                QMessageBox.warning(self, "Invalid Credentials", 
                                  "Please enter both Client ID and Client Secret.")
                return

            # Save credentials
            Config.SPOTIFY_CONFIG['client_id'] = client_id
            Config.SPOTIFY_CONFIG['client_secret'] = client_secret
            Config.save_config()

            self.login_button.setEnabled(True)
            self.status_text.append("✓ Spotify credentials configured")

            QMessageBox.information(self, "Credentials Saved", 
                                  "Spotify credentials have been saved. You can now login.")

    def login_spotify(self):
        """Login to Spotify"""
        try:
            self.status_text.append("Authenticating with Spotify...")
            self.login_button.setEnabled(False)

            success, message = self.spotify_manager.authenticate()

            if success:
                self.status_text.append("✓ " + str(message))
                self.convert_button.setEnabled(len(self.tracks) > 0)

                # Update status
                user_info = self.spotify_manager.get_user_info()
                if user_info:
                    display_name = user_info.get('display_name', 'User')
                    status_text = "Logged in as: " + str(display_name)
                    self.status_label.setText(status_text)
            else:
                self.status_text.append("✗ Authentication failed: " + str(message))
                self.login_button.setEnabled(True)

                error_msg = "Failed to authenticate with Spotify:\n" + str(message)
                QMessageBox.critical(self, "Authentication Failed", error_msg)

        except Exception as e:
            error_msg = "Login error: " + str(e)
            self.status_text.append("✗ " + error_msg)
            self.login_button.setEnabled(True)
            logger.error("Login error: " + str(e) + "\n" + traceback.format_exc())

            QMessageBox.critical(self, "Login Error", error_msg)

    def fetch_tracks(self):
        """Fetch tracks from URL"""
        url = self.url_input.text().strip()

        if not url:
            QMessageBox.warning(self, "No URL", "Please enter a playlist URL.")
            return

        try:
            self.fetch_button.setEnabled(False)
            platform_msg = "Fetching tracks from " + str(self.current_platform) + " URL..."
            self.status_text.append(platform_msg)

            # Create extractor
            extractor = SourceExtractorFactory.create_extractor(
                self.current_platform, self.error_handler, self.db_manager
            )

            # Extract playlist
            playlist_name, tracks = extractor.extract_playlist_info(url)

            self.tracks = tracks
            success_msg = "✓ Found " + str(len(tracks)) + " tracks in '" + str(playlist_name) + "'"
            self.status_text.append(success_msg)

            # Show sample tracks
            if tracks:
                self.status_text.append("\nSample tracks:")
                for i, track in enumerate(tracks[:5]):
                    track_info = "  " + str(i+1) + ". " + str(track.artist) + " - " + str(track.title)
                    self.status_text.append(track_info)
                if len(tracks) > 5:
                    more_msg = "  ... and " + str(len(tracks) - 5) + " more"
                    self.status_text.append(more_msg)

            # Enable convert button if logged in
            user_info = self.spotify_manager.get_user_info()
            if user_info and len(self.tracks) > 0:
                self.convert_button.setEnabled(True)

        except Exception as e:
            error_msg = "Failed to fetch tracks: " + str(e)
            self.status_text.append("✗ " + error_msg)
            logger.error("Fetch error: " + str(e) + "\n" + traceback.format_exc())

            QMessageBox.critical(self, "Fetch Error", error_msg)

        finally:
            self.fetch_button.setEnabled(True)

    def parse_text_tracks(self):
        """Parse tracks from text input"""
        text = self.text_input.toPlainText().strip()

        if not text:
            QMessageBox.warning(self, "No Text", "Please paste some track information.")
            return

        try:
            self.parse_button.setEnabled(False)
            self.status_text.append("Parsing tracks from text...")

            # Create extractor for text parsing
            extractor = SourceExtractorFactory.create_extractor(
                self.current_platform, self.error_handler, self.db_manager
            )

            tracks = extractor.extract_from_text(text)

            self.tracks = tracks
            success_msg = "✓ Parsed " + str(len(tracks)) + " tracks from text"
            self.status_text.append(success_msg)

            # Show sample tracks
            if tracks:
                self.status_text.append("\nParsed tracks:")
                for i, track in enumerate(tracks[:5]):
                    track_info = "  " + str(i+1) + ". " + str(track.artist) + " - " + str(track.title)
                    self.status_text.append(track_info)
                if len(tracks) > 5:
                    more_msg = "  ... and " + str(len(tracks) - 5) + " more"
                    self.status_text.append(more_msg)

            # Enable convert button if logged in
            user_info = self.spotify_manager.get_user_info()
            if user_info and len(self.tracks) > 0:
                self.convert_button.setEnabled(True)

        except Exception as e:
            error_msg = "Failed to parse tracks: " + str(e)
            self.status_text.append("✗ " + error_msg)
            logger.error("Parse error: " + str(e) + "\n" + traceback.format_exc())

            QMessageBox.critical(self, "Parse Error", error_msg)

        finally:
            self.parse_button.setEnabled(True)

    def start_conversion(self):
        """Start the conversion process"""
        if not self.tracks:
            QMessageBox.warning(self, "No Tracks", "Please fetch or parse tracks first.")
            return

        # Get playlist name
        playlist_name, ok = self.get_playlist_name()
        if not ok:
            return

        try:
            self.convert_button.setEnabled(False)
            self.status_text.clear()
            start_msg = "Starting conversion of " + str(len(self.tracks)) + " tracks..."
            self.status_text.append(start_msg)
            self.progress_bar.setValue(0)

            # Create and start worker thread
            self.conversion_worker = ConversionWorker(
                self.spotify_manager, self.tracks, playlist_name
            )
            self.conversion_worker.progress_updated.connect(self.update_progress)
            self.conversion_worker.status_updated.connect(self.update_status)
            self.conversion_worker.finished.connect(self.conversion_finished)
            self.conversion_worker.start()

        except Exception as e:
            error_msg = "Failed to start conversion: " + str(e)
            self.status_text.append("✗ " + error_msg)
            self.convert_button.setEnabled(True)
            logger.error("Conversion start error: " + str(e) + "\n" + traceback.format_exc())

            QMessageBox.critical(self, "Conversion Error", error_msg)

    def get_playlist_name(self):
        """Get playlist name from user"""
        default_name = "Converted Playlist " + str(Config.APP_CONFIG['version'])

        name, ok = QInputDialog.getText(
            self, 
            "Playlist Name", 
            "Enter name for the new Spotify playlist:",
            text=default_name
        )

        return name.strip() if name else default_name, ok

    def update_progress(self, progress_data):
        """Update progress bar and info"""
        self.progress_bar.setValue(int(progress_data['percentage']))

        status = ("Processing " + str(progress_data['current']) + "/" + str(progress_data['total']) + 
                 " (Matched: " + str(progress_data['matched']) + ", Failed: " + str(progress_data['failed']) + ")")
        self.status_label.setText(status)

    def update_status(self, message):
        """Update status text"""
        self.status_text.append(message)
        # Auto-scroll to bottom
        cursor = self.status_text.textCursor()
        cursor.movePosition(cursor.End)
        self.status_text.setTextCursor(cursor)

    def conversion_finished(self, success, message):
        """Handle conversion completion"""
        self.convert_button.setEnabled(True)
        self.progress_bar.setValue(100 if success else 0)

        if success:
            self.status_text.append("\n✓ " + str(message))
            QMessageBox.information(self, "Conversion Complete", message)
        else:
            self.status_text.append("\n✗ " + str(message))
            QMessageBox.critical(self, "Conversion Failed", message)

        self.status_label.setText("Ready")

        # Clean up worker
        if self.conversion_worker:
            self.conversion_worker.quit()
            self.conversion_worker.wait()
            self.conversion_worker = None

    def check_system_health(self):
        """Check system health periodically"""
        try:
            healthy, warnings = SystemMonitor.check_system_health()

            if warnings:
                warning_text = "; ".join(warnings[:2])  # Show first 2 warnings
                warning_msg = "⚠ " + warning_text
                self.system_label.setText(warning_msg)
                self.system_label.setStyleSheet("color: " + Config.COLORS['warning'])
            else:
                system_info = SystemMonitor.get_system_info()
                memory_mb = system_info.get('process_memory_mb', 0)
                memory_msg = "Memory: " + str(memory_mb) + "MB"
                self.system_label.setText(memory_msg)
                self.system_label.setStyleSheet("color: " + Config.COLORS['text_secondary'])

        except Exception as e:
            logger.error("System health check error: " + str(e))

    def closeEvent(self, event):
        """Handle application closing"""
        try:
            # Stop conversion worker if running
            if self.conversion_worker and self.conversion_worker.isRunning():
                self.conversion_worker.stop()
                self.conversion_worker.quit()
                self.conversion_worker.wait(3000)  # Wait up to 3 seconds

            # Clean up database connections
            if hasattr(self, 'db_manager'):
                self.db_manager.close_all_connections()

            logger.info("Application closing")
            event.accept()

        except Exception as e:
            logger.error("Error during cleanup: " + str(e))
            event.accept()

def main():
    """Main application entry point"""
    try:
        # Create QApplication
        app = QApplication(sys.argv)
        app.setApplicationName(Config.APP_CONFIG['app_name'])
        app.setApplicationVersion(Config.APP_CONFIG['version'])

        # Set dark palette
        app.setStyle('Fusion')
        palette = QPalette()
        palette.setColor(QPalette.Window, QColor(25, 20, 20))
        palette.setColor(QPalette.WindowText, QColor(255, 255, 255))
        palette.setColor(QPalette.Base, QColor(35, 35, 35))
        palette.setColor(QPalette.AlternateBase, QColor(53, 53, 53))
        palette.setColor(QPalette.ToolTipBase, QColor(0, 0, 0))
        palette.setColor(QPalette.ToolTipText, QColor(255, 255, 255))
        palette.setColor(QPalette.Text, QColor(255, 255, 255))
        palette.setColor(QPalette.Button, QColor(53, 53, 53))
        palette.setColor(QPalette.ButtonText, QColor(255, 255, 255))
        palette.setColor(QPalette.BrightText, QColor(255, 0, 0))
        palette.setColor(QPalette.Link, QColor(42, 130, 218))
        palette.setColor(QPalette.Highlight, QColor(42, 130, 218))
        palette.setColor(QPalette.HighlightedText, QColor(0, 0, 0))
        app.setPalette(palette)

        # Create main window
        window = PlaylistConverterApp()
        window.show()

        # Handle exceptions
        sys.excepthook = lambda exc_type, exc_value, exc_tb: handle_exception(exc_type, exc_value, exc_tb, window)

        # Run application
        return app.exec_()

    except Exception as e:
        print("Failed to start application: " + str(e))
        traceback.print_exc()
        return 1

def handle_exception(exc_type, exc_value, exc_tb, window=None):
    """Global exception handler"""
    try:
        error_msg = ''.join(traceback.format_exception(exc_type, exc_value, exc_tb))
        logger.error("Unhandled exception: " + error_msg)

        if window:
            error_text = "An unexpected error occurred:\n" + str(exc_value)
            QMessageBox.critical(window, "Unexpected Error", error_text)
    except:
        pass

if __name__ == "__main__":
    sys.exit(main())
