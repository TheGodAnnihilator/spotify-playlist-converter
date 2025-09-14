"""
Enhanced Database module with comprehensive error handling and recovery
"""
import sqlite3
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from contextlib import contextmanager
import threading
import time

logger = logging.getLogger(__name__)

class DatabaseManager:
    """Thread-safe database manager with comprehensive error handling"""

    def __init__(self, db_path: Path = None):
        from config import Config

        self.db_path = db_path or Config.DB_PATH
        self.lock = threading.RLock()
        self._connection_pool = {}
        self._init_attempts = 0
        self._max_init_attempts = 3

        # Ensure database is initialized
        self._initialize_database()

    def _initialize_database(self):
        """Initialize database with retry logic"""
        for attempt in range(self._max_init_attempts):
            try:
                self._init_attempts = attempt + 1
                self._create_tables()
                self._create_indexes()
                self._perform_migrations()
                logger.info(f"Database initialized successfully at {self.db_path}")
                return
            except Exception as e:
                logger.error(f"Database initialization attempt {attempt + 1} failed: {e}")
                if attempt == self._max_init_attempts - 1:
                    raise Exception(f"Failed to initialize database after {self._max_init_attempts} attempts: {e}")
                time.sleep(1)

    @contextmanager
    def get_connection(self):
        """Thread-safe database connection context manager"""
        thread_id = threading.get_ident()

        with self.lock:
            try:
                # Create connection if not exists for this thread
                if thread_id not in self._connection_pool:
                    conn = sqlite3.connect(
                        str(self.db_path),
                        timeout=30.0,
                        check_same_thread=False
                    )
                    conn.execute("PRAGMA foreign_keys = ON")
                    conn.execute("PRAGMA journal_mode = WAL")
                    conn.execute("PRAGMA synchronous = NORMAL")
                    conn.execute("PRAGMA cache_size = 10000")
                    conn.execute("PRAGMA temp_store = MEMORY")
                    self._connection_pool[thread_id] = conn

                conn = self._connection_pool[thread_id]
                yield conn
                conn.commit()

            except sqlite3.Error as e:
                logger.error(f"Database error: {e}")
                if conn:
                    conn.rollback()
                raise
            except Exception as e:
                logger.error(f"Unexpected database error: {e}")
                if conn:
                    conn.rollback()
                raise

    def _create_tables(self):
        """Create database tables with comprehensive schema"""
        with self.get_connection() as conn:
            cursor = conn.cursor()

            # Track mappings cache with enhanced fields
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS track_mappings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_title TEXT NOT NULL,
                    source_artist TEXT NOT NULL,
                    source_album TEXT,
                    source_platform TEXT NOT NULL,
                    spotify_uri TEXT,
                    spotify_name TEXT,
                    spotify_artist TEXT,
                    spotify_album TEXT,
                    confidence_score REAL NOT NULL DEFAULT 0.0,
                    match_method TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_verified TIMESTAMP,
                    verification_count INTEGER DEFAULT 0,
                    is_verified BOOLEAN DEFAULT FALSE
                )
            """)

            # Enhanced error logs
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS error_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    error_type TEXT NOT NULL,
                    error_code TEXT,
                    error_message TEXT NOT NULL,
                    error_context TEXT,
                    function_name TEXT,
                    line_number INTEGER,
                    retry_count INTEGER DEFAULT 0,
                    is_resolved BOOLEAN DEFAULT FALSE,
                    resolution_method TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    resolved_at TIMESTAMP,
                    severity TEXT DEFAULT 'ERROR',
                    user_action_required BOOLEAN DEFAULT FALSE
                )
            """)

            # Comprehensive conversion sessions
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS conversion_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_uuid TEXT UNIQUE NOT NULL,
                    source_platform TEXT NOT NULL,
                    source_url TEXT,
                    source_playlist_name TEXT,
                    source_playlist_id TEXT,
                    target_platform TEXT DEFAULT 'spotify',
                    target_playlist_id TEXT,
                    target_playlist_url TEXT,
                    total_tracks INTEGER DEFAULT 0,
                    successful_matches INTEGER DEFAULT 0,
                    failed_matches INTEGER DEFAULT 0,
                    partial_matches INTEGER DEFAULT 0,
                    duplicate_tracks INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    started_at TIMESTAMP,
                    completed_at TIMESTAMP,
                    status TEXT DEFAULT 'created',
                    progress_percentage REAL DEFAULT 0.0,
                    error_count INTEGER DEFAULT 0,
                    retry_count INTEGER DEFAULT 0,
                    user_notes TEXT,
                    metadata TEXT
                )
            """)

            # Performance metrics
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS performance_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    operation_type TEXT NOT NULL,
                    operation_name TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL,
                    success BOOLEAN NOT NULL,
                    memory_usage_mb REAL,
                    cpu_usage_percent REAL,
                    api_calls_count INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Application settings
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    data_type TEXT NOT NULL DEFAULT 'string',
                    description TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

    def _create_indexes(self):
        """Create database indexes for performance"""
        with self.get_connection() as conn:
            cursor = conn.cursor()

            indexes = [
                "CREATE INDEX IF NOT EXISTS idx_track_mappings_source ON track_mappings(source_title, source_artist)",
                "CREATE INDEX IF NOT EXISTS idx_track_mappings_platform ON track_mappings(source_platform)",
                "CREATE INDEX IF NOT EXISTS idx_track_mappings_confidence ON track_mappings(confidence_score)",
                "CREATE INDEX IF NOT EXISTS idx_error_logs_session ON error_logs(session_id)",
                "CREATE INDEX IF NOT EXISTS idx_error_logs_type ON error_logs(error_type)",
                "CREATE INDEX IF NOT EXISTS idx_error_logs_created ON error_logs(created_at)",
                "CREATE INDEX IF NOT EXISTS idx_sessions_status ON conversion_sessions(status)",
                "CREATE INDEX IF NOT EXISTS idx_sessions_platform ON conversion_sessions(source_platform)",
                "CREATE INDEX IF NOT EXISTS idx_performance_session ON performance_metrics(session_id)",
                "CREATE INDEX IF NOT EXISTS idx_performance_operation ON performance_metrics(operation_type, operation_name)"
            ]

            for index_sql in indexes:
                try:
                    cursor.execute(index_sql)
                except sqlite3.Error as e:
                    logger.warning(f"Failed to create index: {e}")

    def _perform_migrations(self):
        """Perform database schema migrations"""
        with self.get_connection() as conn:
            cursor = conn.cursor()

            # Check current schema version
            try:
                cursor.execute("SELECT value FROM app_settings WHERE key = 'schema_version'")
                result = cursor.fetchone()
                current_version = int(result[0]) if result else 0
            except:
                current_version = 0

            migrations = [
                # Version 1: Add indexes if they don't exist
                {
                    'version': 1,
                    'description': 'Add performance indexes',
                    'sql': []  # Already handled in _create_indexes
                }
            ]

            for migration in migrations:
                if current_version < migration['version']:
                    try:
                        for sql in migration['sql']:
                            cursor.execute(sql)

                        # Update schema version
                        cursor.execute("""
                            INSERT OR REPLACE INTO app_settings (key, value, data_type, description)
                            VALUES ('schema_version', ?, 'integer', 'Database schema version')
                        """, (str(migration['version']),))

                        logger.info(f"Applied migration {migration['version']}: {migration['description']}")

                    except Exception as e:
                        logger.error(f"Migration {migration['version']} failed: {e}")
                        raise

    def cache_track_mapping(self, source_title: str, source_artist: str, 
                           source_album: str = None, source_platform: str = 'unknown',
                           spotify_uri: str = None, spotify_name: str = None,
                           spotify_artist: str = None, spotify_album: str = None,
                           confidence: float = 0.0, match_method: str = None) -> bool:
        """Cache a track mapping result with comprehensive data"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT OR REPLACE INTO track_mappings 
                    (source_title, source_artist, source_album, source_platform,
                     spotify_uri, spotify_name, spotify_artist, spotify_album,
                     confidence_score, match_method, is_verified)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (source_title, source_artist, source_album, source_platform,
                      spotify_uri, spotify_name, spotify_artist, spotify_album,
                      confidence, match_method, confidence >= 0.9))

                logger.debug(f"Cached mapping: {source_artist} - {source_title} -> {spotify_uri}")
                return True

        except Exception as e:
            logger.error(f"Failed to cache track mapping: {e}")
            return False

    def get_cached_mapping(self, source_title: str, source_artist: str, 
                          source_platform: str = None, min_confidence: float = 0.7) -> Optional[Dict]:
        """Get cached track mapping with platform filtering"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()

                base_query = """
                    SELECT spotify_uri, spotify_name, spotify_artist, spotify_album,
                           confidence_score, match_method, is_verified, created_at
                    FROM track_mappings
                    WHERE source_title = ? AND source_artist = ? 
                    AND confidence_score >= ?
                """
                params = [source_title, source_artist, min_confidence]

                if source_platform:
                    base_query += " AND source_platform = ?"
                    params.append(source_platform)

                base_query += " ORDER BY confidence_score DESC, created_at DESC LIMIT 1"

                cursor.execute(base_query, params)
                result = cursor.fetchone()

                if result:
                    return {
                        'spotify_uri': result[0],
                        'spotify_name': result[1],
                        'spotify_artist': result[2],
                        'spotify_album': result[3],
                        'confidence': result[4],
                        'match_method': result[5],
                        'is_verified': bool(result[6]),
                        'cached_at': result[7]
                    }

        except Exception as e:
            logger.error(f"Failed to get cached mapping: {e}")

        return None

    def log_error(self, error_type: str, error_message: str, 
                  error_context: str = None, session_id: str = None,
                  function_name: str = None, retry_count: int = 0,
                  severity: str = 'ERROR', user_action_required: bool = False) -> bool:
        """Log an error with comprehensive details"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO error_logs 
                    (session_id, error_type, error_message, error_context, 
                     function_name, retry_count, severity, user_action_required)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (session_id, error_type, error_message, error_context,
                      function_name, retry_count, severity, user_action_required))

                return True

        except Exception as e:
            logger.error(f"Failed to log error to database: {e}")
            return False

    def create_session(self, source_platform: str, source_url: str = None,
                      source_playlist_name: str = None) -> Optional[str]:
        """Create a new conversion session with UUID"""
        try:
            import uuid
            session_uuid = str(uuid.uuid4())

            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO conversion_sessions 
                    (session_uuid, source_platform, source_url, source_playlist_name, status)
                    VALUES (?, ?, ?, ?, 'created')
                """, (session_uuid, source_platform, source_url, source_playlist_name))

                logger.info(f"Created conversion session: {session_uuid}")
                return session_uuid

        except Exception as e:
            logger.error(f"Failed to create session: {e}")
            return None

    def update_session(self, session_uuid: str, **kwargs) -> bool:
        """Update conversion session with any provided fields"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()

                # Build dynamic update query
                valid_fields = [
                    'source_playlist_id', 'target_playlist_id', 'target_playlist_url',
                    'total_tracks', 'successful_matches', 'failed_matches', 'partial_matches',
                    'duplicate_tracks', 'status', 'progress_percentage', 'error_count',
                    'retry_count', 'user_notes', 'metadata'
                ]

                updates = []
                values = []

                for field, value in kwargs.items():
                    if field in valid_fields:
                        updates.append(f"{field} = ?")
                        values.append(value)

                if not updates:
                    return True

                # Add timestamp updates based on status
                if 'status' in kwargs:
                    if kwargs['status'] == 'in_progress' and 'started_at' not in kwargs:
                        updates.append("started_at = CURRENT_TIMESTAMP")
                    elif kwargs['status'] == 'completed' and 'completed_at' not in kwargs:
                        updates.append("completed_at = CURRENT_TIMESTAMP")

                values.append(session_uuid)
                query = f"UPDATE conversion_sessions SET {', '.join(updates)} WHERE session_uuid = ?"

                cursor.execute(query, values)
                return cursor.rowcount > 0

        except Exception as e:
            logger.error(f"Failed to update session: {e}")
            return False

    def get_session_stats(self, session_uuid: str) -> Optional[Dict]:
        """Get comprehensive session statistics"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT source_platform, source_playlist_name, total_tracks,
                           successful_matches, failed_matches, partial_matches,
                           duplicate_tracks, status, progress_percentage, error_count,
                           retry_count, created_at, started_at, completed_at,
                           target_playlist_id, target_playlist_url
                    FROM conversion_sessions WHERE session_uuid = ?
                """, (session_uuid,))

                result = cursor.fetchone()
                if result:
                    return {
                        'source_platform': result[0],
                        'source_playlist_name': result[1],
                        'total_tracks': result[2] or 0,
                        'successful_matches': result[3] or 0,
                        'failed_matches': result[4] or 0,
                        'partial_matches': result[5] or 0,
                        'duplicate_tracks': result[6] or 0,
                        'status': result[7] or 'created',
                        'progress_percentage': result[8] or 0.0,
                        'error_count': result[9] or 0,
                        'retry_count': result[10] or 0,
                        'created_at': result[11],
                        'started_at': result[12],
                        'completed_at': result[13],
                        'target_playlist_id': result[14],
                        'target_playlist_url': result[15]
                    }

        except Exception as e:
            logger.error(f"Failed to get session stats: {e}")

        return None

    def cleanup_old_data(self, days: int = 30) -> bool:
        """Clean up old logs and cache entries"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()

                cutoff_date = datetime.now() - timedelta(days=days)

                # Clean old error logs (keep only unresolved ones)
                cursor.execute("""
                    DELETE FROM error_logs 
                    WHERE created_at < ? AND is_resolved = TRUE
                """, (cutoff_date,))

                # Clean old track mappings (keep verified ones longer)
                cursor.execute("""
                    DELETE FROM track_mappings 
                    WHERE created_at < ? AND is_verified = FALSE
                """, (cutoff_date,))

                # Clean old performance metrics
                cursor.execute("""
                    DELETE FROM performance_metrics 
                    WHERE created_at < ?
                """, (cutoff_date,))

                # Clean completed sessions older than retention period
                cursor.execute("""
                    DELETE FROM conversion_sessions 
                    WHERE completed_at < ? AND status = 'completed'
                """, (cutoff_date,))

                logger.info(f"Cleaned up data older than {days} days")
                return True

        except Exception as e:
            logger.error(f"Failed to cleanup old data: {e}")
            return False

    def get_statistics(self) -> Dict:
        """Get database statistics"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()

                stats = {}

                # Track mapping stats
                cursor.execute("SELECT COUNT(*) FROM track_mappings")
                stats['total_cached_mappings'] = cursor.fetchone()[0]

                cursor.execute("SELECT COUNT(*) FROM track_mappings WHERE is_verified = TRUE")
                stats['verified_mappings'] = cursor.fetchone()[0]

                # Error stats
                cursor.execute("SELECT COUNT(*) FROM error_logs WHERE is_resolved = FALSE")
                stats['unresolved_errors'] = cursor.fetchone()[0]

                # Session stats
                cursor.execute("SELECT COUNT(*) FROM conversion_sessions")
                stats['total_sessions'] = cursor.fetchone()[0]

                cursor.execute("SELECT COUNT(*) FROM conversion_sessions WHERE status = 'completed'")
                stats['completed_sessions'] = cursor.fetchone()[0]

                return stats

        except Exception as e:
            logger.error(f"Failed to get statistics: {e}")
            return {}

    def health_check(self) -> Tuple[bool, List[str]]:
        """Perform database health check"""
        issues = []

        try:
            # Test basic connectivity
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT 1")

            # Check database integrity
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("PRAGMA integrity_check")
                result = cursor.fetchone()
                if result[0] != 'ok':
                    issues.append(f"Database integrity check failed: {result[0]}")

            # Check disk space (simplified)
            try:
                db_size = self.db_path.stat().st_size
                if db_size > 100 * 1024 * 1024:  # 100MB
                    issues.append(f"Database size is large: {db_size / 1024 / 1024:.1f}MB")
            except:
                pass

        except Exception as e:
            issues.append(f"Database connectivity failed: {e}")

        return len(issues) == 0, issues

    def close_all_connections(self):
        """Close all database connections"""
        with self.lock:
            for conn in self._connection_pool.values():
                try:
                    conn.close()
                except:
                    pass
            self._connection_pool.clear()
