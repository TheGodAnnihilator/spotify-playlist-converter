"""
Robust source platform extractors with multiple fallback methods
Fixed version without problematic decorators
"""
import requests
import re
import json
import time
import urllib.parse as urlparse
from typing import List, Dict, Optional, Tuple
import logging
from datetime import datetime
import threading
import uuid
from pathlib import Path

# Try to import additional libraries with fallbacks
try:
    import yt_dlp
    HAS_YT_DLP = True
except ImportError:
    HAS_YT_DLP = False

try:
    from bs4 import BeautifulSoup
    HAS_BS4 = True
except ImportError:
    HAS_BS4 = False

logger = logging.getLogger(__name__)

class TrackInfo:
    """Enhanced data class for track information"""
    def __init__(self, title: str, artist: str, album: str = None, 
                 duration: int = None, track_id: str = None):
        self.title = self._clean_text(title)
        self.artist = self._clean_text(artist) 
        self.album = self._clean_text(album) if album else None
        self.duration = duration
        self.track_id = track_id
        self.created_at = datetime.now()

    def _clean_text(self, text: str) -> str:
        """Clean and normalize text"""
        if not text:
            return ""

        # Remove extra whitespace and common artifacts
        text = re.sub(r'\s+', ' ', str(text)).strip()

        # Remove common artifacts from web scraping
        artifacts = ['\n', '\t', '\r', '&amp;', '&lt;', '&gt;', '&quot;', '&#39;']
        for artifact in artifacts:
            text = text.replace(artifact, ' ')

        # Final cleanup
        text = re.sub(r'\s+', ' ', text).strip()

        return text

    def __repr__(self):
        return "TrackInfo(title='" + str(self.title) + "', artist='" + str(self.artist) + "', album='" + str(self.album) + "')"

    def to_dict(self):
        return {
            'title': self.title,
            'artist': self.artist,
            'album': self.album,
            'duration': self.duration,
            'track_id': self.track_id,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }

    def is_valid(self) -> bool:
        """Check if track info is valid"""
        return bool(self.title and self.artist and 
                   len(self.title.strip()) > 0 and 
                   len(self.artist.strip()) > 0)

class BaseExtractor:
    """Base class for platform extractors with common functionality"""

    def __init__(self, error_handler, db_manager=None):
        self.error_handler = error_handler
        self.db_manager = db_manager
        self.session_id = str(uuid.uuid4())

        # Setup requests session with proper headers
        self.session = requests.Session()

        # Import config safely
        try:
            from config import Config
            user_agent = Config.get_user_agent()
            connection_timeout = Config.ERROR_CONFIG['connection_timeout']
            read_timeout = Config.ERROR_CONFIG['read_timeout']
        except ImportError:
            user_agent = "Spotify Playlist Converter/1.0.0"
            connection_timeout = 30
            read_timeout = 60

        self.session.headers.update({
            'User-Agent': user_agent,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1'
        })

        # Configure session timeouts and retries
        adapter = requests.adapters.HTTPAdapter(
            max_retries=requests.packages.urllib3.util.retry.Retry(
                total=3,
                backoff_factor=1,
                status_forcelist=[429, 500, 502, 503, 504]
            )
        )
        self.session.mount('http://', adapter)
        self.session.mount('https://', adapter)

        # Set timeouts
        self.timeout = (connection_timeout, read_timeout)

    def _fetch_page(self, url: str) -> str:
        """Fetch webpage content with comprehensive error handling"""
        max_retries = 3
        for attempt in range(max_retries):
            try:
                response = self.session.get(url, timeout=self.timeout)
                response.raise_for_status()

                # Check content type
                content_type = response.headers.get('content-type', '').lower()
                if 'text/html' not in content_type and 'application/json' not in content_type:
                    raise ValueError("Unexpected content type: " + content_type)

                return response.text

            except requests.RequestException as e:
                if attempt == max_retries - 1:
                    logger.error("Request error fetching " + url + ": " + str(e))
                    raise
                else:
                    time.sleep(2 ** attempt)  # Exponential backoff
                    continue
            except Exception as e:
                if attempt == max_retries - 1:
                    logger.error("Error fetching " + url + ": " + str(e))
                    raise
                else:
                    time.sleep(1)
                    continue

    def extract_from_text(self, text_input: str) -> List[TrackInfo]:
        """Extract tracks from pasted text with multiple format support"""
        tracks = []

        if not text_input or not text_input.strip():
            return tracks

        lines = [line.strip() for line in text_input.strip().split('\n') if line.strip()]

        # Try different parsing patterns
        patterns = [
            # Artist - Title
            r'^(.+?)\s*[-–—]\s*(.+)$',
            # Title by Artist
            r'^(.+?)\s+by\s+(.+)$',
            # "Title" by Artist
            r'^"(.+?)"\s+by\s+(.+)$',
            # Artist: Title
            r'^(.+?)\s*:\s*(.+)$',
            # Title | Artist
            r'^(.+?)\s*\|\s*(.+)$',
            # Artist / Title
            r'^(.+?)\s*/\s*(.+)$'
        ]

        for line in lines:
            track_found = False

            for pattern in patterns:
                match = re.match(pattern, line, re.IGNORECASE)
                if match:
                    part1, part2 = match.groups()

                    # For most patterns, assume first part is artist
                    if 'by' in pattern.lower():
                        # "Title by Artist" format
                        title, artist = part1.strip(), part2.strip()
                    else:
                        # "Artist - Title" format (most common)
                        artist, title = part1.strip(), part2.strip()

                    if artist and title and len(artist) > 0 and len(title) > 0:
                        track = TrackInfo(title, artist)
                        if track.is_valid():
                            tracks.append(track)
                            track_found = True
                            break

            # If no pattern matched, try as title only
            if not track_found and len(line) > 2:
                track = TrackInfo(line, "Unknown Artist")
                if track.is_valid():
                    tracks.append(track)

        logger.info("Extracted " + str(len(tracks)) + " tracks from text input")
        return tracks

class YouTubeMusicExtractor(BaseExtractor):
    """Enhanced YouTube Music extractor with multiple methods"""

    def __init__(self, error_handler, db_manager=None):
        super().__init__(error_handler, db_manager)
        self.ytdl_opts = {
            'quiet': True,
            'no_warnings': True,
            'extract_flat': True,
            'ignoreerrors': True,
        } if HAS_YT_DLP else None

    def extract_playlist_info(self, url: str) -> Tuple[str, List[TrackInfo]]:
        """Extract playlist info using multiple methods"""

        # Import validation utils safely
        try:
            from error_handling import ValidationUtils
            valid, error_msg = ValidationUtils.validate_url(url, 'youtube_music')
            if not valid:
                raise ValueError(error_msg)
        except ImportError:
            # Basic validation fallback
            if 'music.youtube.com' not in url.lower():
                raise ValueError("Not a valid YouTube Music URL")

        methods = []

        # Add available extraction methods
        if HAS_YT_DLP:
            methods.append(('yt_dlp', self._extract_with_ytdlp))

        methods.extend([
            ('web_scraping', self._extract_with_scraping),
            ('api_simulation', self._extract_with_api_simulation)
        ])

        last_error = None

        for method_name, method_func in methods:
            try:
                logger.info("Attempting YouTube Music extraction with method: " + method_name)

                playlist_name, tracks = method_func(url)

                if tracks and len(tracks) > 0:
                    logger.info("Successfully extracted " + str(len(tracks)) + " tracks using " + method_name)
                    return playlist_name, tracks
                else:
                    logger.warning("Method " + method_name + " returned no tracks")

            except Exception as e:
                logger.error("Method " + method_name + " failed: " + str(e))
                last_error = e
                continue

        # If all methods failed, raise the last error
        if last_error:
            raise last_error
        else:
            raise Exception("All extraction methods failed and no tracks were found")

    def _extract_with_ytdlp(self, url: str) -> Tuple[str, List[TrackInfo]]:
        """Extract using yt-dlp library"""
        if not HAS_YT_DLP:
            raise Exception("yt-dlp not available")

        try:
            with yt_dlp.YoutubeDL(self.ytdl_opts) as ydl:
                playlist_info = ydl.extract_info(url, download=False)

                playlist_name = playlist_info.get('title', 'YouTube Music Playlist')
                entries = playlist_info.get('entries', [])

                tracks = []
                for entry in entries:
                    if entry:
                        title = entry.get('title', '')
                        uploader = entry.get('uploader', '')
                        duration = entry.get('duration')
                        video_id = entry.get('id', '')

                        # Parse title for artist and song
                        artist, song_title = self._parse_youtube_title(title, uploader)

                        if song_title and artist:
                            track = TrackInfo(
                                title=song_title,
                                artist=artist,
                                duration=duration,
                                track_id=video_id
                            )
                            if track.is_valid():
                                tracks.append(track)

                return playlist_name, tracks

        except Exception as e:
            logger.error("yt-dlp extraction failed: " + str(e))
            raise

    def _extract_with_scraping(self, url: str) -> Tuple[str, List[TrackInfo]]:
        """Extract using web scraping"""
        try:
            html_content = self._fetch_page(url)

            # Extract playlist name
            playlist_name = self._extract_playlist_name_from_html(html_content)

            # Extract tracks using multiple scraping strategies
            tracks = []

            # Strategy 1: Look for JSON data
            json_tracks = self._extract_tracks_from_json(html_content)
            if json_tracks:
                tracks.extend(json_tracks)

            # Strategy 2: Look for structured HTML
            if not tracks and HAS_BS4:
                html_tracks = self._extract_tracks_from_html(html_content)
                tracks.extend(html_tracks)

            # Strategy 3: RegEx patterns as fallback
            if not tracks:
                regex_tracks = self._extract_tracks_with_regex(html_content)
                tracks.extend(regex_tracks)

            return playlist_name, tracks

        except Exception as e:
            logger.error("Web scraping extraction failed: " + str(e))
            raise

    def _extract_with_api_simulation(self, url: str) -> Tuple[str, List[TrackInfo]]:
        """Extract by simulating API calls"""
        try:
            # Extract playlist ID from URL
            playlist_id = self._extract_playlist_id(url)
            if not playlist_id:
                raise ValueError("Could not extract playlist ID from URL")

            # Try to make requests similar to what the YouTube Music app would make
            # This is a simplified simulation - real implementation would need more work

            api_url = "https://music.youtube.com/youtubei/v1/browse"

            headers = {
                'Content-Type': 'application/json',
                'Origin': 'https://music.youtube.com',
                'Referer': 'https://music.youtube.com/',
            }

            # This is a simplified payload - real API calls are more complex
            payload = {
                'context': {
                    'client': {
                        'clientName': 'WEB_REMIX',
                        'clientVersion': '1.0'
                    }
                },
                'browseId': 'VL' + playlist_id
            }

            response = self.session.post(api_url, json=payload, headers=headers, timeout=self.timeout)

            if response.status_code == 200:
                data = response.json()
                # Parse response for tracks (simplified)
                playlist_name = "YouTube Music Playlist"  # Would extract from response
                tracks = []  # Would parse tracks from response

                return playlist_name, tracks
            else:
                raise Exception("API simulation failed with status " + str(response.status_code))

        except Exception as e:
            logger.error("API simulation extraction failed: " + str(e))
            raise

    def _extract_playlist_id(self, url: str) -> Optional[str]:
        """Extract playlist ID from various YouTube Music URL formats"""
        try:
            parsed_url = urlparse.urlparse(url)

            # Handle different URL formats
            if 'list=' in url:
                query_params = urlparse.parse_qs(parsed_url.query)
                playlist_id = query_params.get('list', [None])[0]
                # Remove VL prefix if present
                return playlist_id.replace('VL', '') if playlist_id else None

            # Handle music.youtube.com/playlist/... format
            path_parts = parsed_url.path.split('/')
            if 'playlist' in path_parts:
                idx = path_parts.index('playlist')
                if idx + 1 < len(path_parts):
                    return path_parts[idx + 1]

            return None

        except Exception as e:
            logger.error("Error extracting playlist ID: " + str(e))
            return None

    def _parse_youtube_title(self, title: str, uploader: str) -> Tuple[str, str]:
        """Parse YouTube title to extract artist and song name"""
        if not title:
            return uploader or "Unknown Artist", "Unknown Title"

        # Common patterns in YouTube music titles
        patterns = [
            r'^(.+?)\s*[-–—]\s*(.+)$',  # Artist - Title
            r'^(.+?)\s*\|\s*(.+)$',   # Artist | Title  
            r'^(.+?)\s*:\s*(.+)$',     # Artist: Title
            r'^(.+?)\s*/\s*(.+)$',     # Artist / Title
        ]

        for pattern in patterns:
            match = re.match(pattern, title.strip())
            if match:
                part1, part2 = match.groups()
                # Usually first part is artist, second is title
                return part1.strip(), part2.strip()

        # If no pattern matches, use uploader as artist and title as-is
        return uploader or "Unknown Artist", title.strip()

    def _extract_playlist_name_from_html(self, html: str) -> str:
        """Extract playlist name from HTML"""
        patterns = [
            r'<title>([^<]+)</title>',
            r'"title":"([^"]+)"',
            r'<meta property="og:title" content="([^"]+)"',
            r'"playlistHeaderRenderer":{[^}]*"title":{[^}]*"text":"([^"]+)"'
        ]

        for pattern in patterns:
            match = re.search(pattern, html, re.IGNORECASE)
            if match:
                title = match.group(1)
                # Clean up title
                title = title.replace(' - YouTube Music', '').strip()
                if title and title != 'YouTube Music':
                    return title

        return 'YouTube Music Playlist'

    def _extract_tracks_from_json(self, html: str) -> List[TrackInfo]:
        """Extract tracks from JSON data in HTML"""
        tracks = []

        # Look for JSON-LD structured data
        json_pattern = r'<script type="application/ld\+json">([^<]+)</script>'
        matches = re.findall(json_pattern, html, re.DOTALL)

        for match in matches:
            try:
                data = json.loads(match)
                if isinstance(data, dict) and 'track' in data:
                    track_list = data['track']
                    if isinstance(track_list, list):
                        for track_data in track_list:
                            title = track_data.get('name', '')
                            artist = ''
                            if 'byArtist' in track_data:
                                if isinstance(track_data['byArtist'], dict):
                                    artist = track_data['byArtist'].get('name', '')
                                elif isinstance(track_data['byArtist'], list):
                                    artist = track_data['byArtist'][0].get('name', '')

                            if title and artist:
                                track = TrackInfo(title, artist)
                                if track.is_valid():
                                    tracks.append(track)

            except (json.JSONDecodeError, KeyError, TypeError) as e:
                logger.debug("JSON parsing error: " + str(e))
                continue

        return tracks

    def _extract_tracks_from_html(self, html: str) -> List[TrackInfo]:
        """Extract tracks using BeautifulSoup HTML parsing"""
        if not HAS_BS4:
            return []

        tracks = []

        try:
            soup = BeautifulSoup(html, 'html.parser')

            # Look for common YouTube Music track containers
            selectors = [
                '.song-table-row',
                '.playlist-song',
                '[data-testid="song-row"]',
                '.ytmusic-responsive-list-item-renderer'
            ]

            for selector in selectors:
                elements = soup.select(selector)
                for element in elements:
                    title_elem = element.select_one('.song-title, .title, [data-testid="song-title"]')
                    artist_elem = element.select_one('.song-artist, .artist, [data-testid="song-artist"]')

                    if title_elem and artist_elem:
                        title = title_elem.get_text(strip=True)
                        artist = artist_elem.get_text(strip=True)

                        if title and artist:
                            track = TrackInfo(title, artist)
                            if track.is_valid():
                                tracks.append(track)

                if tracks:  # If we found tracks with this selector, stop trying others
                    break

        except Exception as e:
            logger.error("HTML parsing error: " + str(e))

        return tracks

    def _extract_tracks_with_regex(self, html: str) -> List[TrackInfo]:
        """Extract tracks using regex patterns as fallback"""
        tracks = []

        # Common patterns for track information in YouTube Music HTML
        patterns = [
            r'"title":"([^"]+)"[^}]*"longBylineText"[^}]*"text":"([^"]+)"',
            r'"videoTitle":"([^"]+)"[^}]*"shortBylineText"[^}]*"text":"([^"]+)"',
            r'"flexColumns"[^}]*"text":"([^"]+)"[^}]*"text":"([^"]+)"'
        ]

        for pattern in patterns:
            matches = re.findall(pattern, html)
            for match in matches:
                if len(match) >= 2:
                    title, artist = match[0], match[1]

                    # Clean up extracted text
                    title = re.sub(r'\\u[0-9a-fA-F]{4}', '', title).strip()
                    artist = re.sub(r'\\u[0-9a-fA-F]{4}', '', artist).strip()

                    if title and artist and len(title) > 1 and len(artist) > 1:
                        # Skip obvious non-track entries
                        if any(skip in title.lower() for skip in ['playlist', 'album', 'artist']):
                            continue

                        track = TrackInfo(title, artist)
                        if track.is_valid():
                            tracks.append(track)

            if tracks:  # If we found tracks with this pattern, we can stop
                break

        return tracks

class AppleMusicExtractor(BaseExtractor):
    """Enhanced Apple Music extractor"""

    def __init__(self, error_handler, db_manager=None):
        super().__init__(error_handler, db_manager)

    def extract_playlist_info(self, url: str) -> Tuple[str, List[TrackInfo]]:
        """Extract Apple Music playlist info"""

        # Import validation utils safely
        try:
            from error_handling import ValidationUtils
            valid, error_msg = ValidationUtils.validate_url(url, 'apple_music')
            if not valid:
                raise ValueError(error_msg)
        except ImportError:
            # Basic validation fallback
            if 'music.apple.com' not in url.lower():
                raise ValueError("Not a valid Apple Music URL")

        try:
            html_content = self._fetch_page(url)

            # Extract playlist name
            playlist_name = self._extract_playlist_name(html_content)

            # Extract tracks using multiple methods
            tracks = []

            # Method 1: JSON-LD structured data
            json_tracks = self._extract_tracks_from_json_ld(html_content)
            if json_tracks:
                tracks.extend(json_tracks)

            # Method 2: HTML parsing with BeautifulSoup
            if not tracks and HAS_BS4:
                html_tracks = self._extract_tracks_from_html_parsing(html_content)
                tracks.extend(html_tracks)

            # Method 3: Regex patterns
            if not tracks:
                regex_tracks = self._extract_tracks_with_regex_patterns(html_content)
                tracks.extend(regex_tracks)

            logger.info("Extracted " + str(len(tracks)) + " tracks from Apple Music playlist: " + playlist_name)
            return playlist_name, tracks

        except Exception as e:
            logger.error("Apple Music extraction failed: " + str(e))
            raise

    def _extract_playlist_name(self, html: str) -> str:
        """Extract playlist name from Apple Music HTML"""
        patterns = [
            r'<meta property="og:title" content="([^"]+)"',
            r'<title>([^<]+)</title>',
            r'"name":"([^"]+)"[^}]*"@type":"MusicPlaylist"',
            r'"playlistName":"([^"]+)"'
        ]

        for pattern in patterns:
            match = re.search(pattern, html, re.IGNORECASE)
            if match:
                title = match.group(1).strip()
                # Clean up title
                title = re.sub(r'\s*-\s*Apple Music.*$', '', title, flags=re.IGNORECASE)
                title = re.sub(r'\s*on Apple Music.*$', '', title, flags=re.IGNORECASE)
                if title and len(title) > 0:
                    return title

        return 'Apple Music Playlist'

    def _extract_tracks_from_json_ld(self, html: str) -> List[TrackInfo]:
        """Extract tracks from JSON-LD structured data"""
        tracks = []

        # Find JSON-LD scripts
        json_ld_pattern = r'<script type="application/ld\+json">([^<]+)</script>'
        matches = re.findall(json_ld_pattern, html, re.DOTALL)

        for match in matches:
            try:
                data = json.loads(match)

                # Handle both single objects and arrays
                if isinstance(data, list):
                    data_items = data
                else:
                    data_items = [data]

                for item in data_items:
                    if isinstance(item, dict):
                        # Look for MusicPlaylist type
                        if item.get('@type') == 'MusicPlaylist':
                            track_list = item.get('track', [])

                            if isinstance(track_list, list):
                                for track_data in track_list:
                                    title = track_data.get('name', '')

                                    # Extract artist info
                                    artist = ''
                                    by_artist = track_data.get('byArtist')
                                    if isinstance(by_artist, dict):
                                        artist = by_artist.get('name', '')
                                    elif isinstance(by_artist, list) and len(by_artist) > 0:
                                        artist = by_artist[0].get('name', '')
                                    elif isinstance(by_artist, str):
                                        artist = by_artist

                                    # Extract album info
                                    album = ''
                                    in_album = track_data.get('inAlbum')
                                    if isinstance(in_album, dict):
                                        album = in_album.get('name', '')

                                    if title and artist:
                                        track = TrackInfo(title, artist, album)
                                        if track.is_valid():
                                            tracks.append(track)

                        # Also check for individual MusicRecording items
                        elif item.get('@type') == 'MusicRecording':
                            title = item.get('name', '')

                            artist = ''
                            by_artist = item.get('byArtist')
                            if isinstance(by_artist, dict):
                                artist = by_artist.get('name', '')
                            elif isinstance(by_artist, list) and len(by_artist) > 0:
                                artist = by_artist[0].get('name', '')

                            album = ''
                            in_album = item.get('inAlbum')
                            if isinstance(in_album, dict):
                                album = in_album.get('name', '')

                            if title and artist:
                                track = TrackInfo(title, artist, album)
                                if track.is_valid():
                                    tracks.append(track)

            except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as e:
                logger.debug("JSON-LD parsing error: " + str(e))
                continue

        return tracks

    def _extract_tracks_from_html_parsing(self, html: str) -> List[TrackInfo]:
        """Extract tracks using BeautifulSoup HTML parsing"""
        if not HAS_BS4:
            return []

        tracks = []

        try:
            soup = BeautifulSoup(html, 'html.parser')

            # Common selectors for Apple Music track elements
            selectors = [
                '.track-list-item',
                '.song-row',
                '[data-testid="track-row"]',
                '.tracklist-item',
                '.song-name-wrapper'
            ]

            for selector in selectors:
                elements = soup.select(selector)

                for element in elements:
                    # Try different ways to find title and artist
                    title_selectors = ['.song-name', '.track-title', '.title', 'h3', 'h4']
                    artist_selectors = ['.artist-name', '.track-artist', '.artist', '.subtitle']

                    title = None
                    artist = None

                    # Find title
                    for title_sel in title_selectors:
                        title_elem = element.select_one(title_sel)
                        if title_elem:
                            title = title_elem.get_text(strip=True)
                            if title:
                                break

                    # Find artist
                    for artist_sel in artist_selectors:
                        artist_elem = element.select_one(artist_sel)
                        if artist_elem:
                            artist = artist_elem.get_text(strip=True)
                            if artist:
                                break

                    if title and artist:
                        track = TrackInfo(title, artist)
                        if track.is_valid():
                            tracks.append(track)

                if tracks:  # If we found tracks with this selector, stop trying others
                    break

        except Exception as e:
            logger.error("HTML parsing error: " + str(e))

        return tracks

    def _extract_tracks_with_regex_patterns(self, html: str) -> List[TrackInfo]:
        """Extract tracks using regex patterns"""
        tracks = []

        # Patterns for Apple Music track data
        patterns = [
            r'"name":"([^"]+)"[^}]*"artistName":"([^"]+)"',
            r'"title":"([^"]+)"[^}]*"subtitle":"([^"]+)"',
            r'data-song-name="([^"]*)"[^>]*data-artist-name="([^"]*)"',
            r'"contentName":"([^"]+)"[^}]*"artistName":"([^"]+)"'
        ]

        for pattern in patterns:
            matches = re.findall(pattern, html, re.IGNORECASE)

            for match in matches:
                if len(match) >= 2:
                    title, artist = match[0].strip(), match[1].strip()

                    # Clean up extracted text
                    title = self._clean_extracted_text(title)
                    artist = self._clean_extracted_text(artist)

                    if title and artist and len(title) > 1 and len(artist) > 1:
                        track = TrackInfo(title, artist)
                        if track.is_valid():
                            tracks.append(track)

            if tracks:  # If we found tracks with this pattern, we can stop
                break

        return tracks

    def _clean_extracted_text(self, text: str) -> str:
        """Clean up extracted text from HTML/JSON"""
        if not text:
            return ""

        # Remove HTML entities
        import html
        text = html.unescape(text)

        # Remove Unicode escape sequences
        try:
            text = text.encode('utf-8').decode('unicode_escape', errors='ignore')
        except:
            pass

        # Remove extra whitespace
        text = re.sub(r'\s+', ' ', text).strip()

        return text

class SourceExtractorFactory:
    """Factory for creating appropriate source extractors"""

    @staticmethod
    def create_extractor(platform: str, error_handler, db_manager=None):
        """Create appropriate extractor based on platform"""
        platform = platform.lower().replace(' ', '_')

        extractors = {
            'youtube_music': YouTubeMusicExtractor,
            'youtube': YouTubeMusicExtractor,  # Alias
            'ytmusic': YouTubeMusicExtractor,  # Alias
            'apple_music': AppleMusicExtractor,
            'apple': AppleMusicExtractor,  # Alias
            'applemusic': AppleMusicExtractor  # Alias
        }

        extractor_class = extractors.get(platform)
        if extractor_class:
            return extractor_class(error_handler, db_manager)
        else:
            raise ValueError("Unsupported platform: " + platform)

    @staticmethod
    def detect_platform_from_url(url: str) -> str:
        """Detect platform from URL with enhanced detection"""
        if not url:
            return 'unknown'

        url_lower = url.lower()

        # YouTube Music detection
        if any(domain in url_lower for domain in ['music.youtube.com', 'youtube.com/playlist']):
            return 'youtube_music'

        # Apple Music detection  
        if 'music.apple.com' in url_lower:
            return 'apple_music'

        # Spotify detection
        if any(domain in url_lower for domain in ['open.spotify.com', 'spotify.com', 'spotify:']):
            return 'spotify'

        return 'unknown'

    @staticmethod
    def get_supported_platforms() -> List[str]:
        """Get list of supported platforms"""
        return ['youtube_music', 'apple_music']

    @staticmethod
    def validate_platform_url(url: str, platform: str) -> Tuple[bool, str]:
        """Validate URL for specific platform"""
        try:
            from error_handling import ValidationUtils
            return ValidationUtils.validate_url(url, platform)
        except ImportError:
            # Basic validation fallback
            return True, "URL validation not available"
