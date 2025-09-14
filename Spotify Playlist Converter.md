<img src="https://r2cdn.perplexity.ai/pplx-full-logo-primary-dark%402x.png" style="height:64px;margin-right:32px"/>

# Spotify Playlist Converter

A lightweight desktop application that migrates playlists from YouTube Music and Apple Music into Spotify in one click. Built with robust matching logic, exponential backoff retries, multi-method extraction, local caching, and detailed error logging for reliable, out-of-the-box performance.

***

## Table of Contents

1. [Features](#features)
2. [Architecture](#architecture)
3. [Prerequisites](#prerequisites)
4. [Installation \& Setup](#installation--setup)
5. [Configuration](#configuration)
6. [Usage](#usage)
7. [How It Works](#how-it-works)

8. [Dependency Installer](#1-dependency-installer)
9. [Configuration Manager](#2-configuration-manager)
10. [Error Handling](#3-error-handling)
11. [Source Extraction](#4-source-extraction)
12. [Spotify Integration](#5-spotify-integration)
13. [GUI \& Conversion Flow](#6-gui--conversion-flow)
1. [Logging \& Debugging](#logging--debugging)
2. [Testing](#testing)
3. [Packaging](#packaging)
4. [License](#license)

***

## Features

- **One-Click Playlist Migration** from YouTube Music or Apple Music to Spotify
- **Multi-Method Extraction**: `yt-dlp`, web scraping, API simulation for maximum reliability
- **Robust Matching**: Fuzzy and exact matching strategies with configurable confidence threshold
- **Exponential Backoff \& Retries** on network/API failures
- **Local Caching** in SQLite to speed up repeat conversions and avoid duplicate API calls
- **Detailed Error Logging** with context, stack traces, and circuit-breaker logic
- **Dark-Themed GUI** built with PyQt5 and a responsive progress bar
- **Cross-Platform**: Works on Windows, macOS, and Linux
- **Self-Bootstrap**: Automatic dependency installation via `launcher.py`

***

## Architecture

```text
+--------------------+
| launcher.py        |
| └─ Installs deps   |
| └─ Launches main   |
+--------------------+
         ↓
+--------------------+
| config.py          |
| └─ Paths & Logs    |
| └─ Loads/Saves CFG |
+--------------------+
         ↓
+--------------------+
| database.py        |
| └─ SQLite WAL DB   |
| └─ Caching API     |
+--------------------+
         ↓
+--------------------+
| error_handling.py  |
| └─ Context Manager |
| └─ Retry Logic     |
| └─ System Monitor  |
+--------------------+
         ↓
+--------------------+
| extractors.py      |
| └─ BaseExtractor   |
| └─ YouTubeMusic    |
| └─ AppleMusic      |
+--------------------+
         ↓
+--------------------+
| spotify_manager.py |
| └─ Auth & OAuth    |
| └─ Search & Match  |
| └─ Playlist CRUD   |
+--------------------+
         ↓
+--------------------+
| main_app.py        |
| └─ PyQt5 GUI       |
| └─ ConversionFlow  |
| └─ Progress & Logs |
+--------------------+
```


***

## Prerequisites

- Python 3.8 or higher
- Internet access for API calls
- Spotify Developer account for Client ID \& Secret

***

## Installation \& Setup

1. **Clone the repository**

```bash
git clone https://github.com/your-username/spotify-playlist-converter.git
cd spotify-playlist-converter
```

2. **Run the launcher**
This will install all dependencies automatically and start the app:

```bash
python launcher.py
```

3. **First-Time Browser OAuth**
A browser window will open to authenticate your Spotify account. Approve and allow the requested scopes.

***

## Configuration

- **Config file**: `~/.spotify_converter/config.json`
- **Database**: `~/.spotify_converter/converter.db` (SQLite WAL)
- **Log file**: `~/.spotify_converter/app.log`

You can manually edit `config.json` to adjust:

```json
{
  "spotify": {
    "client_id": "YOUR_CLIENT_ID",
    "client_secret": "YOUR_CLIENT_SECRET",
    "redirect_uri": "http://localhost:8888/callback",
    "scope": "playlist-modify-private playlist-modify-public user-read-private"
  },
  "error_handling": {
    "match_threshold": 0.7,
    "batch_size": 100,
    "connection_timeout": 30,
    "read_timeout": 60
  },
  "app": {
    "version": "1.0.0",
    "debug_mode": false
  }
}
```


***

## Usage

1. **Launch** via `python launcher.py`
2. **Select Source**: Choose “YouTube Music” or “Apple Music”
3. **Fetch Tracks**:
    - Paste playlist URL and click **Fetch Tracks**, or
    - Paste lines of `Artist - Title` text and click **Parse Text**
4. **Setup Spotify**: Click **Setup Spotify Credentials**, enter Client ID \& Secret, then **Login**
5. **Convert**: Click **Create Playlist \& Convert Tracks**
6. **Progress**: Monitor progress bar and status log
7. **Complete**: View summary dialog of matches/adds/failures

***

## How It Works

### 1. Dependency Installer

- `launcher.py` uses pip subprocess calls with multiple strategies (user, force-reinstall…)
- Falls back to alternatives (e.g. PySide2 for Qt, `levenshtein` for string similarity)


### 2. Configuration Manager (`config.py`)

- Initializes application directories (`~/.spotify_converter/`), config, cache, logs
- Loads and saves `config.json` safely


### 3. Error Handling (`error_handling.py`)

- `ErrorContext`: context manager logging exceptions with stack traces
- `RobustErrorHandler`: manual retry loops, exponential backoff, circuit-breaker tracking
- `SystemMonitor`: periodic CPU/memory checks


### 4. Source Extraction (`extractors.py`)

- **BaseExtractor**: HTTP session with retries, timeouts
- **YouTubeMusicExtractor**: uses `yt-dlp`, BeautifulSoup, and regex fallbacks
- **AppleMusicExtractor**: JSON-LD, HTML parsing, regex fallbacks
- **TrackInfo**: cleans and validates `Artist – Title` data


### 5. Spotify Integration (`spotify_manager.py`)

- **OAuth2** via `spotipy.SpotifyOAuth`
- **Manual retry** for authentication, search, and playlist operations
- **Search Strategies**: exact, quoted, fuzzy, truncated, weighted confidence
- **Database Caching** of previous mappings to minimize API calls


### 6. GUI \& Conversion Flow (`main_app.py`)

- **PyQt5** dark-themed, responsive layout
- **Worker Thread** prevents GUI freeze during network calls
- **Progress Bar** and live status updates
- **Detailed Summary** of matches, additions, and failures

***

## Logging \& Debugging

- **Console + File** logging at `~/.spotify_converter/app.log`
- Adjust log level in `config.json` under `"app":{"debug_mode":true,"log_level":"DEBUG"}`
- Query SQLite DB for cached mappings and session history

***

## Testing

A test script verifies imports, config, database, and error handling:

```bash
python test_modules.py
```

If all tests pass, proceed to `launcher.py`.

***

## Packaging

To generate a single executable:

1. **Install PyInstaller** via pip
2. **Run** once to install dependencies:

```bash
python launcher.py
```

3. **Package**

```bash
pyinstaller --onefile --windowed launcher.py
```

4. **Distribute** the generated binary—no Python installation required

***

## License

MIT License. See [LICENSE](LICENSE) for details.
Feel free to modify and redistribute!
Enjoy seamless playlist migration! 🎵

