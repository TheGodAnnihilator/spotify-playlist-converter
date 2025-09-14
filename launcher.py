"""
Spotify Playlist Converter - Bootstrap Launcher
Auto-installs dependencies and launches the main application
"""
import sys
import subprocess
import os
import importlib
import time
from pathlib import Path

class DependencyInstaller:
    """Handles automatic dependency installation with progress feedback"""

    REQUIRED_PACKAGES = [
        ('PyQt5', 'PyQt5>=5.15.0'),
        ('spotipy', 'spotipy>=2.22.0'),
        ('requests', 'requests>=2.25.0'),
        ('python-Levenshtein', 'python-Levenshtein>=0.20.0'),
        ('aiohttp', 'aiohttp>=3.8.0'),
        ('configparser', 'configparser>=5.0.0')
    ]

    def __init__(self):
        self.installed_packages = set()
        self.failed_packages = []

    def check_package(self, package_name):
        """Check if a package is already installed"""
        try:
            importlib.import_module(package_name.replace('-', '_'))
            return True
        except ImportError:
            return False

    def install_package(self, package_spec, package_name):
        """Install a single package with error handling"""
        print(f"Installing {package_name}...")
        try:
            # Use --user flag for user-level installation to avoid permission issues
            result = subprocess.run([
                sys.executable, '-m', 'pip', 'install', '--user', '--upgrade', package_spec
            ], capture_output=True, text=True, timeout=300)

            if result.returncode == 0:
                print(f"✓ Successfully installed {package_name}")
                self.installed_packages.add(package_name)
                return True
            else:
                print(f"✗ Failed to install {package_name}: {result.stderr}")
                self.failed_packages.append((package_name, result.stderr))
                return False

        except subprocess.TimeoutExpired:
            print(f"✗ Timeout installing {package_name}")
            self.failed_packages.append((package_name, "Installation timeout"))
            return False
        except Exception as e:
            print(f"✗ Error installing {package_name}: {str(e)}")
            self.failed_packages.append((package_name, str(e)))
            return False

    def ensure_pip(self):
        """Ensure pip is available and updated"""
        try:
            import pip
        except ImportError:
            print("Installing pip...")
            import ensurepip
            ensurepip.bootstrap()

        # Upgrade pip
        try:
            subprocess.run([sys.executable, '-m', 'pip', 'install', '--user', '--upgrade', 'pip'], 
                         capture_output=True, timeout=60)
        except:
            pass  # Ignore pip upgrade failures

    def install_dependencies(self):
        """Install all required dependencies"""
        print("=" * 50)
        print("Spotify Playlist Converter - Dependency Installer")
        print("=" * 50)

        # Ensure pip is available
        self.ensure_pip()

        # Check and install each package
        for package_name, package_spec in self.REQUIRED_PACKAGES:
            if self.check_package(package_name):
                print(f"✓ {package_name} is already installed")
                self.installed_packages.add(package_name)
            else:
                self.install_package(package_spec, package_name)
                time.sleep(1)  # Brief delay between installations

        # Report results
        print("\n" + "=" * 50)
        if self.failed_packages:
            print(f"Installation completed with {len(self.failed_packages)} failures:")
            for pkg, error in self.failed_packages:
                print(f"  ✗ {pkg}: {error}")

            print("\nTrying alternative installation methods...")
            self._try_alternative_installations()
        else:
            print("All dependencies installed successfully!")

        print("=" * 50)
        return len(self.failed_packages) == 0

    def _try_alternative_installations(self):
        """Try alternative installation methods for failed packages"""
        for package_name, _ in self.failed_packages[:]:
            if package_name == 'PyQt5':
                # Try installing PyQt5 without version constraint
                if self.install_package('PyQt5', 'PyQt5 (fallback)'):
                    self.failed_packages = [(p, e) for p, e in self.failed_packages if p != package_name]
            elif package_name == 'python-Levenshtein':
                # Try Levenshtein as alternative
                if self.install_package('Levenshtein', 'Levenshtein (alternative)'):
                    self.failed_packages = [(p, e) for p, e in self.failed_packages if p != package_name]

def main():
    """Main bootstrap function"""
    try:
        # Install dependencies
        installer = DependencyInstaller()
        success = installer.install_dependencies()

        if not success:
            print("\n⚠️  Some dependencies failed to install.")
            print("The application may not work correctly.")
            response = input("Do you want to continue anyway? (y/n): ")
            if response.lower() != 'y':
                return

        print("\n🚀 Launching Spotify Playlist Converter...")
        time.sleep(2)

        # Import and launch the main application
        try:
            from main_app import PlaylistConverterApp
            from PyQt5.QtWidgets import QApplication

            app = QApplication(sys.argv)
            converter = PlaylistConverterApp()
            converter.show()
            sys.exit(app.exec_())

        except ImportError as e:
            print(f"\n❌ Failed to import main application: {e}")
            print("Please ensure all dependencies are properly installed.")
            input("Press Enter to exit...")

    except KeyboardInterrupt:
        print("\n\nInstallation cancelled by user.")
    except Exception as e:
        print(f"\n❌ Unexpected error during bootstrap: {e}")
        input("Press Enter to exit...")

if __name__ == "__main__":
    main()
