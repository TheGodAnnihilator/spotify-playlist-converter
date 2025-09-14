"""
Bulletproof Spotify API Manager with comprehensive error handling and recovery
Final version without problematic decorators
"""
import spotipy
from spotipy.oauth2 import SpotifyOAuth, SpotifyClientCredentials
import re
import time
import json
from typing import List, Dict, Optional, Tuple
import logging
from datetime import datetime, timedelta
import threading
import uuid

# Try to import Levenshtein with fallbacks
try:
    from Levenshtein import ratio
    HAS_LEVENSHTEIN = True
except ImportError:
    try:
        from levenshtein import ratio
        HAS_LEVENSHTEIN = True
    except ImportError:
        HAS_LEVENSHTEIN = False
        # Fallback implementation
        def ratio(a, b):
            """Simple ratio calculation fallback"""
            if not a or not b:
                return 0.0
            if a == b:
                return 1.0
            # Simple character-based similarity
            return 1.0 - (abs(len(a) - len(b)) / max(len(a), len(b), 1))

logger = logging.getLogger(__name__)

class SpotifyManager:
    """Bulletproof Spotify API manager with comprehensive error handling"""

    def __init__(self, db_manager, error_handler):
        self.db_manager = db_manager
        self.error_handler = error_handler
        self.sp = None
        self.auth_manager = None

        # Import config here to avoid circular imports
        try:
            from config import Config
            self.config = Config.SPOTIFY_CONFIG
            self.match_threshold = Config.ERROR_CONFIG['match_threshold']
        except ImportError:
            # Fallback configuration
            self.config = {
                'client_id': '',
                'client_secret': '',
                'redirect_uri': 'http://localhost:8888/callback',
                'scope': 'playlist-modify-private playlist-modify-public user-read-private'
            }
            self.match_threshold = 0.7

        self.session_id = str(uuid.uuid4())
        self.lock = threading.RLock()
        self._cache = {}
        self._rate_limit_reset = {}

        # Authentication state
        self._auth_state = {
            'authenticated': False,
            'user_info': None,
            'token_expires_at': None,
            'last_auth_attempt': None,
            'auth_failures': 0
        }

        # Performance metrics
        self._metrics = {
            'api_calls': 0,
            'successful_searches': 0,
            'failed_searches': 0,
            'cache_hits': 0,
            'total_processing_time': 0.0
        }

    def authenticate(self, client_id: str = None, client_secret: str = None, 
                    force_reauth: bool = False) -> Tuple[bool, str]:
        """Authenticate with Spotify API with comprehensive error handling"""

        with self.lock:
            # Check if already authenticated and not forcing reauth
            if (self._auth_state['authenticated'] and not force_reauth and
                self._auth_state['token_expires_at'] and
                datetime.now() < self._auth_state['token_expires_at']):
                user_name = self._auth_state['user_info'].get('display_name', 'User') if self._auth_state['user_info'] else 'User'
                return True, "Already authenticated as " + str(user_name)

            # Apply retry logic manually
            max_retries = 3
            for attempt in range(max_retries):
                try:
                    # Use provided credentials or fall back to config
                    client_id = client_id or self.config['client_id']
                    client_secret = client_secret or self.config['client_secret']

                    # Validate credentials
                    if not client_id or not client_secret:
                        return False, "Spotify Client ID and Secret are required"

                    if len(client_id.strip()) < 10 or len(client_secret.strip()) < 10:
                        return False, "Invalid credentials format"

                    # Import config to save credentials
                    try:
                        from config import Config
                        cache_path = str(Config.CACHE_DIR / ".spotify_cache")
                    except ImportError:
                        cache_path = ".spotify_cache"

                    # Set up OAuth with error handling
                    self.auth_manager = SpotifyOAuth(
                        client_id=client_id,
                        client_secret=client_secret,
                        redirect_uri=self.config['redirect_uri'],
                        scope=self.config['scope'],
                        cache_path=cache_path,
                        show_dialog=False,
                        open_browser=True
                    )

                    # Create Spotify client
                    self.sp = spotipy.Spotify(auth_manager=self.auth_manager)

                    # Test authentication with user info
                    user_info = self.sp.current_user()

                    if not user_info:
                        raise Exception("Failed to get user information - authentication may have failed")

                    # Update authentication state
                    self._auth_state.update({
                        'authenticated': True,
                        'user_info': user_info,
                        'token_expires_at': datetime.now() + timedelta(hours=1),  # Conservative estimate
                        'last_auth_attempt': datetime.now(),
                        'auth_failures': 0
                    })

                    # Save credentials to config if they work
                    try:
                        from config import Config
                        Config.SPOTIFY_CONFIG['client_id'] = client_id
                        Config.SPOTIFY_CONFIG['client_secret'] = client_secret
                        Config.save_config()
                    except ImportError:
                        pass

                    success_msg = "Successfully authenticated as " + str(user_info.get('display_name', 'Unknown User'))
                    logger.info(success_msg)

                    return True, success_msg

                except spotipy.SpotifyException as e:
                    self._auth_state['auth_failures'] += 1
                    error_msg = "Spotify API error during authentication: " + str(e)

                    if hasattr(e, 'http_status'):
                        if e.http_status == 401:
                            error_msg = "Invalid client credentials - please check your Client ID and Secret"
                            break  # Don't retry auth errors
                        elif e.http_status == 403:
                            error_msg = "Access forbidden - please check your app permissions"
                            break  # Don't retry permission errors
                        elif e.http_status == 429:
                            error_msg = "Rate limited during authentication - please try again later"
                            if attempt < max_retries - 1:
                                time.sleep(2 ** attempt)  # Exponential backoff
                                continue

                    if attempt == max_retries - 1:
                        logger.error(error_msg)
                        return False, error_msg

                except Exception as e:
                    if attempt == max_retries - 1:
                        self._auth_state['auth_failures'] += 1
                        error_msg = "Authentication failed: " + str(e)
                        logger.error(error_msg)
                        return False, error_msg
                    else:
                        time.sleep(1)  # Brief delay before retry
                        continue

            return False, "Authentication failed after multiple attempts"

    def _ensure_authenticated(self) -> bool:
        """Ensure we have valid authentication"""
        if not self._auth_state['authenticated']:
            return False

        # Check token expiry
        if (self._auth_state['token_expires_at'] and 
            datetime.now() >= self._auth_state['token_expires_at']):
            logger.info("Token expired, attempting refresh...")
            success, _ = self.authenticate(force_reauth=True)
            return success

        return True

    def normalize_text(self, text: str) -> str:
        """Enhanced text normalization for better matching"""
        if not text:
            return ""

        # Convert to lowercase
        text = text.lower()

        # Handle special characters and accents
        try:
            import unicodedata
            text = unicodedata.normalize('NFKD', text)
        except ImportError:
            pass

        # Remove or replace special characters
        replacements = {
            '&': 'and',
            '+': 'and', 
            '@': 'at',
            '$': 's',
            '%': 'percent'
        }

        for old, new in replacements.items():
            text = text.replace(old, new)

        # Remove special characters and extra spaces - fix regex
        text = re.sub(r'[^\w\s]', ' ', text)
        text = re.sub(r'\s+', ' ', text).strip()

        # Remove common filler words
        stop_words = {
            'feat', 'ft', 'featuring', 'remix', 'remaster', 'remastered', 
            'version', 'edit', 'radio', 'explicit', 'clean', 'deluxe',
            'bonus', 'track', 'single', 'ep', 'lp', 'vol', 'volume',
            'the', 'a', 'an'
        }

        words = text.split()
        words = [word for word in words if word not in stop_words and len(word) > 1]

        return ' '.join(words)

    def search_track(self, title: str, artist: str, album: str = None, 
                    session_id: str = None) -> Optional[Dict]:
        """Search for track with comprehensive matching and caching"""

        start_time = time.time()

        try:
            if not self._ensure_authenticated():
                raise Exception("Not authenticated with Spotify")

            # Generate cache key
            cache_key = self.normalize_text(title) + "|" + self.normalize_text(artist) + "|" + self.normalize_text(album or '')

            # Check cache first
            if cache_key in self._cache:
                self._metrics['cache_hits'] += 1
                cached_result = self._cache[cache_key]
                logger.debug("Cache hit for: " + str(artist) + " - " + str(title))
                return cached_result

            # Check database cache
            try:
                db_cached = self.db_manager.get_cached_mapping(
                    title, artist, 'spotify', self.match_threshold
                )

                if db_cached and db_cached['confidence'] >= self.match_threshold:
                    result = {
                        'uri': db_cached['spotify_uri'],
                        'name': db_cached.get('spotify_name', title),
                        'artist': db_cached.get('spotify_artist', artist),
                        'album': db_cached.get('spotify_album', album),
                        'confidence': db_cached['confidence'],
                        'match_method': db_cached.get('match_method', 'cached'),
                        'from_cache': True
                    }
                    self._cache[cache_key] = result
                    self._metrics['cache_hits'] += 1
                    return result
            except Exception as e:
                logger.debug("Database cache lookup failed: " + str(e))

            # Perform search with multiple strategies
            best_match = self._perform_comprehensive_search(title, artist, album)

            # Cache the result
            self._cache[cache_key] = best_match

            # Store in database
            if best_match:
                try:
                    self.db_manager.cache_track_mapping(
                        source_title=title,
                        source_artist=artist,
                        source_album=album,
                        source_platform='spotify',
                        spotify_uri=best_match['uri'],
                        spotify_name=best_match['name'],
                        spotify_artist=best_match['artist'],
                        spotify_album=best_match['album'],
                        confidence=best_match['confidence'],
                        match_method=best_match['match_method']
                    )
                except Exception as e:
                    logger.debug("Database cache store failed: " + str(e))

                self._metrics['successful_searches'] += 1
            else:
                # Cache negative results too (with lower confidence)
                try:
                    self.db_manager.cache_track_mapping(
                        source_title=title,
                        source_artist=artist,
                        source_album=album,
                        source_platform='spotify',
                        confidence=0.0,
                        match_method='no_match_found'
                    )
                except Exception as e:
                    logger.debug("Database negative cache store failed: " + str(e))

                self._metrics['failed_searches'] += 1

            return best_match

        except Exception as e:
            self._metrics['failed_searches'] += 1
            logger.error("Search failed for " + str(artist) + " - " + str(title) + ": " + str(e))
            return None  # Return None instead of raising
        finally:
            self._metrics['total_processing_time'] += time.time() - start_time

    def _perform_comprehensive_search(self, title: str, artist: str, album: str = None) -> Optional[Dict]:
        """Perform comprehensive search with multiple strategies"""

        # Normalize search terms
        norm_title = self.normalize_text(title)
        norm_artist = self.normalize_text(artist)
        norm_album = self.normalize_text(album) if album else ""

        # Multiple search strategies with decreasing specificity
        search_strategies = []

        # Strategy 1: Exact match with all fields
        if norm_album:
            search_strategies.append({
                'query': 'track:"' + norm_title + '" artist:"' + norm_artist + '" album:"' + norm_album + '"',
                'weight': 1.0,
                'method': 'exact_all_fields'
            })

        # Strategy 2: Exact track and artist
        search_strategies.extend([
            {
                'query': 'track:"' + norm_title + '" artist:"' + norm_artist + '"',
                'weight': 0.95,
                'method': 'exact_track_artist'
            },
            {
                'query': '"' + norm_title + '" "' + norm_artist + '"',
                'weight': 0.9,
                'method': 'quoted_title_artist'
            },
            {
                'query': norm_title + ' ' + norm_artist,
                'weight': 0.85,
                'method': 'simple_title_artist'
            }
        ])

        # Strategy 3: Fuzzy matching
        if len(norm_title) > 3 and len(norm_artist) > 3:
            # Remove one word at a time for fuzzy matching
            title_words = norm_title.split()
            artist_words = norm_artist.split()

            if len(title_words) > 1:
                search_strategies.append({
                    'query': ' '.join(title_words[:-1]) + ' ' + norm_artist,
                    'weight': 0.8,
                    'method': 'fuzzy_title_truncated'
                })

            if len(artist_words) > 1:
                search_strategies.append({
                    'query': norm_title + ' ' + ' '.join(artist_words[:-1]),
                    'weight': 0.8,
                    'method': 'fuzzy_artist_truncated'
                })

        # Strategy 4: Individual words
        first_title_word = norm_title.split()[0] if norm_title.split() else norm_title
        search_strategies.append({
            'query': 'artist:"' + norm_artist + '" "' + first_title_word + '"',
            'weight': 0.75,
            'method': 'artist_first_word'
        })

        best_match = None
        best_confidence = 0

        for strategy in search_strategies:
            try:
                self._metrics['api_calls'] += 1

                logger.debug("Searching with strategy " + strategy['method'] + ": " + strategy['query'])

                results = self.sp.search(q=strategy['query'], type='track', limit=50, market='US')

                for track in results['tracks']['items']:
                    confidence = self._calculate_match_confidence(
                        title, artist, album,
                        track['name'],
                        track['artists'][0]['name'],
                        track['album']['name']
                    )

                    # Apply strategy weight
                    weighted_confidence = confidence * strategy['weight']

                    if weighted_confidence > best_confidence:
                        best_confidence = weighted_confidence
                        best_match = {
                            'uri': track['uri'],
                            'name': track['name'],
                            'artist': track['artists'][0]['name'],
                            'album': track['album']['name'],
                            'confidence': confidence,
                            'weighted_confidence': weighted_confidence,
                            'match_method': strategy['method'],
                            'from_cache': False,
                            'popularity': track.get('popularity', 0),
                            'explicit': track.get('explicit', False)
                        }

                    # If we found a very good match, we can stop early
                    if weighted_confidence >= 0.95:
                        logger.debug("Found excellent match with confidence " + "{:.3f}".format(weighted_confidence))
                        return best_match

                # Small delay between strategies to avoid rate limiting
                time.sleep(0.1)

            except spotipy.SpotifyException as e:
                if hasattr(e, 'http_status') and e.http_status == 429:  # Rate limited
                    retry_after = 1
                    if hasattr(e, 'headers') and e.headers:
                        retry_after = int(e.headers.get('Retry-After', 1))
                    logger.warning("Rate limited, waiting " + str(retry_after) + "s")
                    time.sleep(retry_after)
                    continue
                else:
                    logger.warning("Spotify API error in strategy " + strategy['method'] + ": " + str(e))
                    continue
            except Exception as e:
                logger.warning("Search strategy " + strategy['method'] + " failed: " + str(e))
                continue

        # Return best match if it meets minimum threshold
        if best_match and best_match['confidence'] >= self.match_threshold:
            logger.debug("Found match with confidence " + "{:.3f}".format(best_match['confidence']) + ": " + best_match['name'] + " by " + best_match['artist'])
            return best_match

        logger.debug("No suitable match found (best confidence: " + "{:.3f}".format(best_confidence) + ")")
        return None

    def _calculate_match_confidence(self, orig_title: str, orig_artist: str, orig_album: str,
                                  found_title: str, found_artist: str, found_album: str) -> float:
        """Calculate confidence score using multiple factors"""

        # Normalize all strings for comparison
        orig_title_norm = self.normalize_text(orig_title)
        orig_artist_norm = self.normalize_text(orig_artist)
        orig_album_norm = self.normalize_text(orig_album or "")

        found_title_norm = self.normalize_text(found_title)
        found_artist_norm = self.normalize_text(found_artist)
        found_album_norm = self.normalize_text(found_album or "")

        # Calculate individual similarity scores
        title_similarity = ratio(orig_title_norm, found_title_norm)
        artist_similarity = ratio(orig_artist_norm, found_artist_norm)

        # Bonus for exact matches (case insensitive)
        title_exact_bonus = 0.1 if orig_title_norm == found_title_norm else 0
        artist_exact_bonus = 0.1 if orig_artist_norm == found_artist_norm else 0

        # Base confidence (title and artist are most important)
        confidence = (title_similarity * 0.6) + (artist_similarity * 0.4)
        confidence += title_exact_bonus + artist_exact_bonus

        # Album bonus (only if original album is provided)
        if orig_album_norm and found_album_norm:
            album_similarity = ratio(orig_album_norm, found_album_norm)
            album_exact_bonus = 0.05 if orig_album_norm == found_album_norm else 0

            # Blend in album similarity (10% weight)
            confidence = (confidence * 0.9) + (album_similarity * 0.1) + album_exact_bonus

        # Penalize if strings are very different lengths (indicates different songs)
        title_length_diff = abs(len(orig_title_norm) - len(found_title_norm))
        artist_length_diff = abs(len(orig_artist_norm) - len(found_artist_norm))

        max_title_len = max(len(orig_title_norm), len(found_title_norm), 1)
        max_artist_len = max(len(orig_artist_norm), len(found_artist_norm), 1)

        if title_length_diff > max_title_len * 0.5:
            confidence *= 0.9

        if artist_length_diff > max_artist_len * 0.5:
            confidence *= 0.9

        # Ensure confidence is between 0 and 1
        return max(0.0, min(1.0, confidence))

    def create_playlist(self, name: str, description: str = "", public: bool = False) -> Tuple[bool, str]:
        """Create Spotify playlist with error handling"""

        try:
            if not self._ensure_authenticated():
                return False, "Not authenticated with Spotify"

            user_id = self._auth_state['user_info']['id']

            # Ensure playlist name is valid
            if not name or not name.strip():
                name = "Converted Playlist " + datetime.now().strftime('%Y-%m-%d %H:%M')

            # Create description if not provided
            if not description:
                description = "Playlist converted using Spotify Playlist Converter on " + datetime.now().strftime('%Y-%m-%d')

            playlist = self.sp.user_playlist_create(
                user=user_id,
                name=name[:100],  # Spotify has name length limits
                public=public,
                description=description[:300]  # Spotify has description length limits
            )

            playlist_id = playlist['id']
            playlist_url = playlist['external_urls']['spotify']

            logger.info("Created playlist: " + name + " (" + playlist_id + ")")
            return True, playlist_id

        except spotipy.SpotifyException as e:
            error_msg = "Spotify API error creating playlist: " + str(e)
            if hasattr(e, 'http_status'):
                if e.http_status == 401:
                    error_msg = "Authentication expired - please re-authenticate"
                elif e.http_status == 403:
                    error_msg = "Permission denied - check your Spotify app permissions"

            logger.error(error_msg)
            return False, error_msg

        except Exception as e:
            error_msg = "Failed to create playlist: " + str(e)
            logger.error(error_msg)
            return False, error_msg

    def add_tracks_to_playlist(self, playlist_id: str, track_uris: List[str], 
                              progress_callback: callable = None) -> Tuple[int, int, List[str]]:
        """Add tracks to playlist with comprehensive error handling and progress tracking"""

        if not self._ensure_authenticated():
            raise Exception("Not authenticated with Spotify")

        if not track_uris:
            return 0, 0, []

        successful_adds = 0
        failed_adds = 0
        failed_uris = []

        # Import config for batch size
        try:
            from config import Config
            batch_size = min(Config.ERROR_CONFIG['batch_size'], 100)  # Spotify max is 100
        except ImportError:
            batch_size = 100

        total_batches = (len(track_uris) + batch_size - 1) // batch_size

        logger.info("Adding " + str(len(track_uris)) + " tracks in " + str(total_batches) + " batches")

        for batch_idx, i in enumerate(range(0, len(track_uris), batch_size)):
            batch = track_uris[i:i + batch_size]

            try:
                # Filter out invalid URIs
                valid_uris = [uri for uri in batch if uri and uri.startswith('spotify:track:')]

                if not valid_uris:
                    failed_adds += len(batch)
                    failed_uris.extend(batch)
                    continue

                # Add batch to playlist
                self.sp.playlist_add_items(playlist_id, valid_uris)
                successful_adds += len(valid_uris)

                logger.debug("Added batch " + str(batch_idx + 1) + "/" + str(total_batches) + " (" + str(len(valid_uris)) + " tracks)")

                # Update progress
                if progress_callback:
                    progress_callback({
                        'batch': batch_idx + 1,
                        'total_batches': total_batches,
                        'successful_adds': successful_adds,
                        'failed_adds': failed_adds
                    })

                # Rate limiting prevention
                time.sleep(0.2)

            except spotipy.SpotifyException as e:
                logger.error("Spotify error adding batch " + str(batch_idx) + ": " + str(e))

                if hasattr(e, 'http_status') and e.http_status == 429:  # Rate limited
                    retry_after = 5
                    if hasattr(e, 'headers') and e.headers:
                        retry_after = int(e.headers.get('Retry-After', 5))
                    logger.warning("Rate limited, waiting " + str(retry_after) + "s")
                    time.sleep(retry_after)

                    # Retry this batch
                    try:
                        self.sp.playlist_add_items(playlist_id, valid_uris)
                        successful_adds += len(valid_uris)
                        continue
                    except Exception:
                        pass

                # Try adding tracks individually
                for uri in batch:
                    try:
                        if uri and uri.startswith('spotify:track:'):
                            self.sp.playlist_add_items(playlist_id, [uri])
                            successful_adds += 1
                            time.sleep(0.1)
                    except Exception as individual_error:
                        logger.error("Failed to add individual track " + str(uri) + ": " + str(individual_error))
                        failed_adds += 1
                        failed_uris.append(uri)

            except Exception as e:
                logger.error("Unexpected error adding batch " + str(batch_idx) + ": " + str(e))
                failed_adds += len(batch)
                failed_uris.extend(batch)

        logger.info("Playlist update complete: " + str(successful_adds) + " successful, " + str(failed_adds) + " failed")
        return successful_adds, failed_adds, failed_uris

    def get_user_info(self) -> Optional[Dict]:
        """Get current user information with error handling"""
        try:
            if not self._ensure_authenticated():
                return None

            return self._auth_state['user_info']

        except Exception as e:
            logger.error("Failed to get user info: " + str(e))
            return None

    def get_metrics(self) -> Dict:
        """Get performance metrics"""
        with self.lock:
            return self._metrics.copy()

    def reset_metrics(self):
        """Reset performance metrics"""
        with self.lock:
            self._metrics = {
                'api_calls': 0,
                'successful_searches': 0,
                'failed_searches': 0,
                'cache_hits': 0,
                'total_processing_time': 0.0
            }

    def clear_cache(self):
        """Clear in-memory cache"""
        with self.lock:
            self._cache.clear()

    def health_check(self) -> Tuple[bool, List[str]]:
        """Perform health check"""
        issues = []

        try:
            # Check authentication
            if not self._auth_state['authenticated']:
                issues.append("Not authenticated with Spotify")
            elif self._auth_state['auth_failures'] > 5:
                issues.append("High authentication failure count: " + str(self._auth_state['auth_failures']))

            # Check metrics
            metrics = self.get_metrics()
            if metrics['api_calls'] > 0:
                total_searches = metrics['successful_searches'] + metrics['failed_searches']
                if total_searches > 0:
                    success_rate = metrics['successful_searches'] / total_searches * 100
                    if success_rate < 50:
                        issues.append("Low search success rate: " + "{:.1f}".format(success_rate) + "%")

            # Test API connectivity if authenticated
            if self._auth_state['authenticated'] and self.sp:
                try:
                    self.sp.current_user()
                except Exception as e:
                    issues.append("Spotify API connectivity test failed: " + str(e))

        except Exception as e:
            issues.append("Health check error: " + str(e))

        return len(issues) == 0, issues
