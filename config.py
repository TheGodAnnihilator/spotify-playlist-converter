"""
Enhanced Configuration module with auto-setup and validation
"""
import os
import sys
import json
from pathlib import Path
import logging

class Config:
    # Spotify Brand Colors
    COLORS = {
        'background': '#191414',
        'primary_accent': '#1DB954',
        'secondary_accent': '#535353',
        'text_primary': '#FFFFFF',
        'text_secondary': '#B3B3B3',
        'error': '#E22134',
        'warning': '#FFA500',
        'success': '#1ED760'
    }

    # Typography
    FONTS = {
        'primary': 'Circular Std, Montserrat, Arial, sans-serif',
        'secondary': 'Circular Std Book, Open Sans, Arial, sans-serif',
        'size_header': 16,
        'size_body': 12,
        'size_small': 10
    }

    # API Configuration
    SPOTIFY_CONFIG = {
        'client_id': '',
        'client_secret': '',
        'redirect_uri': 'http://localhost:8888/callback',
        'scope': 'playlist-modify-private playlist-modify-public user-read-private'
    }

    # Error Handling Configuration
    ERROR_CONFIG = {
        'max_retries': 5,
        'base_delay': 1,
        'max_delay': 32,
        'match_threshold': 0.7,
        'batch_size': 100,
        'connection_timeout': 30,
        'read_timeout': 60
    }

    # Application Configuration
    APP_CONFIG = {
        'version': '1.0.0',
        'app_name': 'Spotify Playlist Converter',
        'author': 'Playlist Converter Team',
        'debug_mode': False,
        'log_level': 'INFO'
    }

    # Paths
    BASE_DIR = Path.home() / '.spotify_converter'
    CONFIG_FILE = BASE_DIR / 'config.json'
    DB_PATH = BASE_DIR / 'converter.db'
    LOG_FILE = BASE_DIR / 'app.log'
    CACHE_DIR = BASE_DIR / 'cache'

    @classmethod
    def ensure_directories(cls):
        """Ensure all required directories exist"""
        try:
            cls.BASE_DIR.mkdir(exist_ok=True)
            cls.CACHE_DIR.mkdir(exist_ok=True)
            return True
        except Exception as e:
            print(f"Error creating directories: {e}")
            return False

    @classmethod
    def setup_logging(cls):
        """Setup application logging"""
        try:
            cls.ensure_directories()

            log_format = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
            logging.basicConfig(
                level=getattr(logging, cls.APP_CONFIG['log_level']),
                format=log_format,
                handlers=[
                    logging.FileHandler(cls.LOG_FILE),
                    logging.StreamHandler(sys.stdout)
                ]
            )

            # Suppress verbose third-party logs
            logging.getLogger('urllib3').setLevel(logging.WARNING)
            logging.getLogger('requests').setLevel(logging.WARNING)
            logging.getLogger('spotipy').setLevel(logging.WARNING)

            return True
        except Exception as e:
            print(f"Error setting up logging: {e}")
            return False

    @classmethod
    def load_config(cls):
        """Load configuration from file"""
        try:
            if cls.CONFIG_FILE.exists():
                with open(cls.CONFIG_FILE, 'r') as f:
                    config_data = json.load(f)

                # Update configurations
                cls.SPOTIFY_CONFIG.update(config_data.get('spotify', {}))
                cls.ERROR_CONFIG.update(config_data.get('error_handling', {}))
                cls.APP_CONFIG.update(config_data.get('app', {}))

                return True
        except Exception as e:
            logging.error(f"Error loading config: {e}")

        return False

    @classmethod
    def save_config(cls):
        """Save current configuration to file"""
        try:
            cls.ensure_directories()

            config_data = {
                'spotify': cls.SPOTIFY_CONFIG,
                'error_handling': cls.ERROR_CONFIG,
                'app': cls.APP_CONFIG
            }

            with open(cls.CONFIG_FILE, 'w') as f:
                json.dump(config_data, f, indent=2)

            return True
        except Exception as e:
            logging.error(f"Error saving config: {e}")
            return False

    @classmethod
    def load_spotify_credentials(cls):
        """Load Spotify credentials from environment or config"""
        # Try environment variables first
        env_client_id = os.getenv('SPOTIFY_CLIENT_ID')
        env_client_secret = os.getenv('SPOTIFY_CLIENT_SECRET')

        if env_client_id and env_client_secret:
            cls.SPOTIFY_CONFIG['client_id'] = env_client_id
            cls.SPOTIFY_CONFIG['client_secret'] = env_client_secret
            return True

        # Load from config file
        return cls.load_config()

    @classmethod
    def validate_config(cls):
        """Validate current configuration"""
        issues = []

        # Check Spotify credentials
        if not cls.SPOTIFY_CONFIG['client_id']:
            issues.append("Spotify Client ID not configured")

        if not cls.SPOTIFY_CONFIG['client_secret']:
            issues.append("Spotify Client Secret not configured")

        # Check paths
        if not cls.ensure_directories():
            issues.append("Cannot create required directories")

        return issues

    @classmethod
    def get_user_agent(cls):
        """Get user agent string for HTTP requests"""
        return f"{cls.APP_CONFIG['app_name']}/{cls.APP_CONFIG['version']} (Python/{sys.version.split()[0]})"

    @classmethod
    def initialize(cls):
        """Initialize configuration system"""
        success = True

        # Setup directories
        if not cls.ensure_directories():
            success = False

        # Setup logging
        if not cls.setup_logging():
            success = False

        # Load configuration
        cls.load_spotify_credentials()

        return success
