"""
Bulletproof error handling utilities with comprehensive recovery mechanisms
"""
import time
import functools
import logging
import traceback
import sys
import threading
from typing import Callable, Any, Optional, Tuple, Dict, List
from datetime import datetime, timedelta
import uuid
import psutil
import os

logger = logging.getLogger(__name__)

class ErrorContext:
    """Context manager for error tracking and recovery"""

    def __init__(self, operation_name: str, session_id: str = None, 
                 critical: bool = False, db_manager=None):
        self.operation_name = operation_name
        self.session_id = session_id or str(uuid.uuid4())
        self.critical = critical
        self.db_manager = db_manager
        self.start_time = None
        self.errors = []
        self.warnings = []

    def __enter__(self):
        self.start_time = time.time()
        logger.debug(f"Starting operation: {self.operation_name}")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        duration = time.time() - self.start_time

        if exc_type is not None:
            error_info = {
                'type': exc_type.__name__,
                'message': str(exc_val),
                'traceback': traceback.format_exception(exc_type, exc_val, exc_tb),
                'operation': self.operation_name,
                'session_id': self.session_id,
                'duration': duration,
                'critical': self.critical
            }

            self.errors.append(error_info)

            if self.db_manager:
                self.db_manager.log_error(
                    error_type=exc_type.__name__,
                    error_message=str(exc_val),
                    error_context=self.operation_name,
                    session_id=self.session_id,
                    function_name=self.operation_name,
                    severity='CRITICAL' if self.critical else 'ERROR',
                    user_action_required=self.critical
                )

            logger.error(f"Operation {self.operation_name} failed: {exc_val}")

            # Don't suppress critical errors
            return not self.critical
        else:
            logger.debug(f"Operation {self.operation_name} completed in {duration:.2f}s")
            return True

class RobustErrorHandler:
    """Advanced error handler with multiple recovery strategies"""

    def __init__(self, db_manager=None):
        self.db_manager = db_manager
        self.retry_counts = {}
        self.circuit_breakers = {}
        self.error_patterns = {}
        self.recovery_strategies = {
            'network': self._handle_network_error,
            'auth': self._handle_auth_error,
            'rate_limit': self._handle_rate_limit,
            'server': self._handle_server_error,
            'client': self._handle_client_error,
            'timeout': self._handle_timeout_error,
            'json': self._handle_json_error,
            'database': self._handle_database_error
        }

        # Configuration
        self.config = {
            'max_retries': 5,
            'base_delay': 1,
            'max_delay': 60,
            'exponential_base': 2,
            'jitter': True,
            'circuit_breaker_threshold': 10,
            'circuit_breaker_timeout': 300,  # 5 minutes
            'timeout_multiplier': 1.5
        }

    def retry_with_recovery(self, max_retries: int = None, base_delay: float = None,
                           max_delay: float = None, operation_name: str = None,
                           critical: bool = False, session_id: str = None):
        """Advanced retry decorator with error classification and recovery"""

        if max_retries is None:
            max_retries = self.config['max_retries']
        if base_delay is None:
            base_delay = self.config['base_delay']
        if max_delay is None:
            max_delay = self.config['max_delay']

        def decorator(func: Callable) -> Callable:
            @functools.wraps(func)
            def wrapper(*args, **kwargs):
                func_name = operation_name or func.__name__
                retry_key = f"{func_name}:{threading.get_ident()}"

                # Check circuit breaker
                if self._is_circuit_open(func_name):
                    raise Exception(f"Circuit breaker open for {func_name}")

                last_exception = None

                for attempt in range(max_retries + 1):
                    try:
                        # Record attempt
                        if retry_key not in self.retry_counts:
                            self.retry_counts[retry_key] = 0
                        self.retry_counts[retry_key] = attempt

                        # Execute function with context
                        with ErrorContext(func_name, session_id, critical, self.db_manager) as ctx:
                            result = func(*args, **kwargs)

                        # Success - reset circuit breaker
                        self._record_success(func_name)
                        return result

                    except Exception as e:
                        last_exception = e

                        # Classify error
                        error_type = self._classify_error(e)

                        # Record failure
                        self._record_failure(func_name)

                        # Check if this is the final attempt
                        if attempt == max_retries:
                            logger.error(f"Final failure for {func_name} after {attempt} retries: {e}")
                            if self.db_manager:
                                self.db_manager.log_error(
                                    error_type=type(e).__name__,
                                    error_message=str(e),
                                    error_context=f"{func_name} - Final attempt {attempt}",
                                    session_id=session_id,
                                    function_name=func_name,
                                    retry_count=attempt,
                                    severity='CRITICAL' if critical else 'ERROR',
                                    user_action_required=critical
                                )
                            raise e

                        # Apply recovery strategy
                        should_retry, delay_override = self._apply_recovery_strategy(
                            error_type, e, func_name, attempt
                        )

                        if not should_retry:
                            logger.error(f"Error marked as non-retryable: {e}")
                            raise e

                        # Calculate delay
                        if delay_override is not None:
                            delay = delay_override
                        else:
                            delay = min(
                                base_delay * (self.config['exponential_base'] ** attempt),
                                max_delay
                            )

                            # Add jitter
                            if self.config['jitter']:
                                import random
                                delay *= (0.5 + random.random() * 0.5)

                        logger.warning(f"Attempt {attempt + 1} failed for {func_name}, retrying in {delay:.1f}s: {e}")
                        time.sleep(delay)

                raise last_exception

            return wrapper
        return decorator

    def _classify_error(self, error: Exception) -> str:
        """Classify error type for appropriate handling"""
        error_msg = str(error).lower()
        error_type_name = type(error).__name__.lower()

        # Network errors
        if any(keyword in error_msg for keyword in 
               ['connection', 'network', 'unreachable', 'timeout', 'dns']):
            return 'network'

        # Authentication errors
        if any(keyword in error_msg for keyword in 
               ['auth', 'unauthorized', 'forbidden', 'token', 'credential']):
            return 'auth'

        # Rate limiting
        if '429' in error_msg or 'rate limit' in error_msg or 'quota' in error_msg:
            return 'rate_limit'

        # Server errors
        if any(code in error_msg for code in ['500', '502', '503', '504']):
            return 'server'

        # Client errors
        if any(code in error_msg for code in ['400', '404', '422']):
            return 'client'

        # Timeout errors
        if 'timeout' in error_type_name or 'timeout' in error_msg:
            return 'timeout'

        # JSON errors
        if 'json' in error_type_name or 'json' in error_msg:
            return 'json'

        # Database errors
        if 'sqlite' in error_type_name or 'database' in error_msg:
            return 'database'

        return 'unknown'

    def _apply_recovery_strategy(self, error_type: str, error: Exception, 
                               func_name: str, attempt: int) -> Tuple[bool, Optional[float]]:
        """Apply recovery strategy based on error type"""
        strategy = self.recovery_strategies.get(error_type, self._handle_unknown_error)
        return strategy(error, func_name, attempt)

    def _handle_network_error(self, error: Exception, func_name: str, attempt: int) -> Tuple[bool, Optional[float]]:
        """Handle network-related errors"""
        # Exponential backoff with max delay
        delay = min(5 * (2 ** attempt), 60)
        logger.info(f"Network error in {func_name}, retrying with {delay}s delay")
        return True, delay

    def _handle_auth_error(self, error: Exception, func_name: str, attempt: int) -> Tuple[bool, Optional[float]]:
        """Handle authentication errors"""
        # Try to refresh tokens if possible
        if attempt == 0:
            logger.warning(f"Authentication error in {func_name}, may need token refresh")
            return True, 2.0
        else:
            logger.error(f"Persistent authentication error in {func_name}")
            return False, None

    def _handle_rate_limit(self, error: Exception, func_name: str, attempt: int) -> Tuple[bool, Optional[float]]:
        """Handle rate limiting errors"""
        # Extract retry-after header if available
        retry_after = None
        if hasattr(error, 'response') and hasattr(error.response, 'headers'):
            retry_after = error.response.headers.get('Retry-After')

        if retry_after:
            delay = int(retry_after) + 1
        else:
            # Exponential backoff starting from 10 seconds
            delay = min(10 * (2 ** attempt), 300)  # Max 5 minutes

        logger.warning(f"Rate limited in {func_name}, waiting {delay}s")
        return True, delay

    def _handle_server_error(self, error: Exception, func_name: str, attempt: int) -> Tuple[bool, Optional[float]]:
        """Handle server errors (5xx)"""
        delay = min(3 * (2 ** attempt), 30)  # Max 30 seconds
        logger.info(f"Server error in {func_name}, retrying with {delay}s delay")
        return True, delay

    def _handle_client_error(self, error: Exception, func_name: str, attempt: int) -> Tuple[bool, Optional[float]]:
        """Handle client errors (4xx)"""
        # Most client errors shouldn't be retried
        error_msg = str(error).lower()
        if '404' in error_msg:
            logger.error(f"Resource not found in {func_name}: {error}")
            return False, None
        elif '400' in error_msg:
            logger.error(f"Bad request in {func_name}: {error}")
            return False, None
        else:
            # Some 4xx errors might be temporary
            if attempt < 2:
                return True, 5.0
            return False, None

    def _handle_timeout_error(self, error: Exception, func_name: str, attempt: int) -> Tuple[bool, Optional[float]]:
        """Handle timeout errors"""
        delay = min(2 * (2 ** attempt), 20)
        logger.info(f"Timeout in {func_name}, retrying with {delay}s delay")
        return True, delay

    def _handle_json_error(self, error: Exception, func_name: str, attempt: int) -> Tuple[bool, Optional[float]]:
        """Handle JSON parsing errors"""
        if attempt < 3:  # JSON errors might be temporary
            delay = 1 + attempt
            logger.info(f"JSON error in {func_name}, retrying with {delay}s delay")
            return True, delay
        return False, None

    def _handle_database_error(self, error: Exception, func_name: str, attempt: int) -> Tuple[bool, Optional[float]]:
        """Handle database errors"""
        error_msg = str(error).lower()
        if 'locked' in error_msg:
            delay = 0.5 + (attempt * 0.5)  # Short delays for locks
            logger.info(f"Database locked in {func_name}, retrying with {delay}s delay")
            return True, delay
        elif 'disk' in error_msg or 'space' in error_msg:
            logger.error(f"Disk space error in {func_name}: {error}")
            return False, None
        else:
            if attempt < 2:
                delay = 1 + attempt
                return True, delay
            return False, None

    def _handle_unknown_error(self, error: Exception, func_name: str, attempt: int) -> Tuple[bool, Optional[float]]:
        """Handle unknown errors with conservative approach"""
        if attempt < 2:  # Only retry twice for unknown errors
            delay = 2 + attempt
            logger.info(f"Unknown error in {func_name}, conservative retry with {delay}s delay")
            return True, delay
        return False, None

    def _is_circuit_open(self, func_name: str) -> bool:
        """Check if circuit breaker is open for function"""
        if func_name not in self.circuit_breakers:
            return False

        breaker = self.circuit_breakers[func_name]
        if breaker['state'] != 'open':
            return False

        # Check if timeout has passed
        if time.time() - breaker['opened_at'] > self.config['circuit_breaker_timeout']:
            breaker['state'] = 'half_open'
            logger.info(f"Circuit breaker for {func_name} moved to half-open")
            return False

        return True

    def _record_success(self, func_name: str):
        """Record successful operation"""
        if func_name in self.circuit_breakers:
            breaker = self.circuit_breakers[func_name]
            if breaker['state'] == 'half_open':
                breaker['state'] = 'closed'
                breaker['failure_count'] = 0
                logger.info(f"Circuit breaker for {func_name} closed after successful operation")

    def _record_failure(self, func_name: str):
        """Record failed operation"""
        if func_name not in self.circuit_breakers:
            self.circuit_breakers[func_name] = {
                'state': 'closed',
                'failure_count': 0,
                'opened_at': None
            }

        breaker = self.circuit_breakers[func_name]
        breaker['failure_count'] += 1

        if (breaker['state'] == 'closed' and 
            breaker['failure_count'] >= self.config['circuit_breaker_threshold']):
            breaker['state'] = 'open'
            breaker['opened_at'] = time.time()
            logger.warning(f"Circuit breaker for {func_name} opened after {breaker['failure_count']} failures")

class ValidationUtils:
    """Comprehensive validation utilities"""

    @staticmethod
    def validate_url(url: str, platform: str = None) -> Tuple[bool, str]:
        """Enhanced URL validation with platform-specific checks"""
        if not url or not url.strip():
            return False, "URL cannot be empty"

        url = url.strip()

        # Basic URL format check
        if not url.startswith(('http://', 'https://')):
            return False, "URL must start with http:// or https://"

        # Check for malicious patterns
        suspicious_patterns = ['javascript:', 'data:', 'file:', 'ftp://']
        if any(pattern in url.lower() for pattern in suspicious_patterns):
            return False, "URL contains suspicious protocol"

        # Platform-specific validation
        if platform:
            return ValidationUtils._validate_platform_url(url, platform.lower())

        return True, "URL format is valid"

    @staticmethod
    def _validate_platform_url(url: str, platform: str) -> Tuple[bool, str]:
        """Platform-specific URL validation"""
        url_lower = url.lower()

        validators = {
            'youtube_music': ValidationUtils._validate_youtube_music_url,
            'apple_music': ValidationUtils._validate_apple_music_url,
            'spotify': ValidationUtils._validate_spotify_url
        }

        validator = validators.get(platform)
        if validator:
            return validator(url_lower)

        return True, f"No specific validation for {platform}"

    @staticmethod
    def _validate_youtube_music_url(url: str) -> Tuple[bool, str]:
        """Validate YouTube Music URL"""
        if 'music.youtube.com' not in url:
            return False, "Not a valid YouTube Music URL"
        if 'playlist' not in url and 'list=' not in url:
            return False, "URL must be a playlist URL"
        return True, "Valid YouTube Music playlist URL"

    @staticmethod
    def _validate_apple_music_url(url: str) -> Tuple[bool, str]:
        """Validate Apple Music URL"""
        if 'music.apple.com' not in url:
            return False, "Not a valid Apple Music URL"
        if 'playlist' not in url:
            return False, "URL must be a playlist URL"
        return True, "Valid Apple Music playlist URL"

    @staticmethod
    def _validate_spotify_url(url: str) -> Tuple[bool, str]:
        """Validate Spotify URL"""
        if not any(domain in url for domain in ['open.spotify.com', 'spotify.com']):
            return False, "Not a valid Spotify URL"
        if 'playlist' not in url:
            return False, "URL must be a playlist URL"
        return True, "Valid Spotify playlist URL"

    @staticmethod
    def validate_credentials(client_id: str, client_secret: str) -> Tuple[bool, List[str]]:
        """Validate Spotify API credentials"""
        issues = []

        if not client_id or not client_id.strip():
            issues.append("Client ID is required")
        elif len(client_id.strip()) < 10:
            issues.append("Client ID appears to be too short")

        if not client_secret or not client_secret.strip():
            issues.append("Client Secret is required")
        elif len(client_secret.strip()) < 10:
            issues.append("Client Secret appears to be too short")

        return len(issues) == 0, issues

class ProgressTracker:
    """Advanced progress tracking with estimates and statistics"""

    def __init__(self, total_items: int, callback: Callable[[Dict], None] = None):
        self.total_items = total_items
        self.completed_items = 0
        self.failed_items = 0
        self.skipped_items = 0
        self.callback = callback
        self.start_time = time.time()
        self.last_update = self.start_time
        self.operation_times = []
        self.lock = threading.Lock()

    def update(self, success: bool = True, skipped: bool = False, 
               message: str = "", operation_time: float = None):
        """Thread-safe progress update"""
        with self.lock:
            if skipped:
                self.skipped_items += 1
            elif success:
                self.completed_items += 1
            else:
                self.failed_items += 1

            if operation_time:
                self.operation_times.append(operation_time)
                # Keep only recent times for better estimates
                if len(self.operation_times) > 100:
                    self.operation_times = self.operation_times[-50:]

            self.last_update = time.time()

            if self.callback:
                self.callback(self.get_progress_info())

    def get_progress_info(self) -> Dict:
        """Get comprehensive progress information"""
        with self.lock:
            processed = self.completed_items + self.failed_items + self.skipped_items
            percentage = (processed / self.total_items * 100) if self.total_items > 0 else 0
            elapsed_time = time.time() - self.start_time

            # Calculate estimates
            avg_time_per_item = elapsed_time / processed if processed > 0 else 0
            remaining_items = max(0, self.total_items - processed)
            estimated_remaining_time = avg_time_per_item * remaining_items

            # Calculate rates
            if self.operation_times:
                recent_avg_time = sum(self.operation_times) / len(self.operation_times)
                items_per_second = 1 / recent_avg_time if recent_avg_time > 0 else 0
            else:
                items_per_second = processed / elapsed_time if elapsed_time > 0 else 0

            return {
                'total': self.total_items,
                'completed': self.completed_items,
                'failed': self.failed_items,
                'skipped': self.skipped_items,
                'processed': processed,
                'remaining': remaining_items,
                'percentage': percentage,
                'elapsed_time': elapsed_time,
                'estimated_remaining_time': estimated_remaining_time,
                'success_rate': (self.completed_items / processed * 100) if processed > 0 else 0,
                'items_per_second': items_per_second,
                'is_complete': processed >= self.total_items
            }

    def is_complete(self) -> bool:
        """Check if all items have been processed"""
        with self.lock:
            return (self.completed_items + self.failed_items + self.skipped_items) >= self.total_items

class SystemMonitor:
    """Monitor system resources and performance"""

    @staticmethod
    def get_system_info() -> Dict:
        """Get current system information"""
        try:
            return {
                'cpu_percent': psutil.cpu_percent(interval=1),
                'memory_percent': psutil.virtual_memory().percent,
                'memory_available_mb': psutil.virtual_memory().available // 1024 // 1024,
                'disk_usage_percent': psutil.disk_usage(os.getcwd()).percent,
                'process_memory_mb': psutil.Process().memory_info().rss // 1024 // 1024,
                'process_cpu_percent': psutil.Process().cpu_percent(),
                'active_threads': threading.active_count()
            }
        except Exception as e:
            logger.error(f"Failed to get system info: {e}")
            return {}

    @staticmethod
    def check_system_health() -> Tuple[bool, List[str]]:
        """Check system health and resource availability"""
        warnings = []

        try:
            # Memory check
            memory = psutil.virtual_memory()
            if memory.percent > 90:
                warnings.append(f"High memory usage: {memory.percent:.1f}%")

            # Disk space check
            disk = psutil.disk_usage(os.getcwd())
            if disk.percent > 95:
                warnings.append(f"Low disk space: {disk.percent:.1f}% used")

            # CPU check
            cpu_percent = psutil.cpu_percent(interval=1)
            if cpu_percent > 95:
                warnings.append(f"High CPU usage: {cpu_percent:.1f}%")

        except Exception as e:
            warnings.append(f"System monitoring error: {e}")

        return len(warnings) == 0, warnings
