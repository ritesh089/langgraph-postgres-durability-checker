"""
Auto-Resume Module

Provides automatic detection and resume of failed LangGraph workflows.
Configurable, production-ready, and safe for multi-instance deployments.
"""

import time
import logging
import threading
from typing import Callable, Any, Dict, Optional
from datetime import datetime
from dataclasses import dataclass
from .lock_manager import PostgresLockManager
from .workflow_resume import WorkflowResumeManager, WorkflowCheckpoint

logger = logging.getLogger(__name__)


@dataclass
class AutoResumeConfig:
    """Configuration for auto-resume behavior."""
    
    # Detection settings
    check_interval: int = 60  # How often to check for failed workflows (seconds)
    min_age_minutes: int = 5  # Minimum age to consider workflow failed
    max_age_hours: int = 24   # Maximum age to consider for resume
    
    # Retry settings
    max_retries: int = 3      # Maximum retry attempts per workflow
    backoff_seconds: int = 60  # Base backoff time between retries (exponential)
    
    # Concurrency settings
    max_concurrent_resumes: int = 1  # Maximum concurrent resume operations
    
    # Cleanup settings
    cleanup_old_checkpoints: bool = False  # Auto-cleanup old checkpoints
    cleanup_days: int = 7  # Days to keep checkpoints
    cleanup_interval_hours: int = 24  # How often to run cleanup
    
    def __post_init__(self):
        """Validate configuration."""
        if self.check_interval < 1:
            raise ValueError("check_interval must be >= 1")
        if self.min_age_minutes < 1:
            raise ValueError("min_age_minutes must be >= 1")
        if self.max_age_hours < 1:
            raise ValueError("max_age_hours must be >= 1")
        if self.max_retries < 1:
            raise ValueError("max_retries must be >= 1")
        if self.backoff_seconds < 0:
            raise ValueError("backoff_seconds must be >= 0")


@dataclass
class RetryTracker:
    """Track retry attempts for a workflow."""
    thread_id: str
    workflow_id: str
    first_detected: datetime
    retry_count: int = 0
    last_retry: Optional[datetime] = None
    last_error: Optional[str] = None
    
    def can_retry(self, max_retries: int) -> bool:
        """Check if workflow can be retried."""
        return self.retry_count < max_retries
    
    def should_retry(self, backoff_seconds: int) -> bool:
        """Check if enough time has passed for retry (exponential backoff)."""
        if self.last_retry is None:
            return True
        
        elapsed = (datetime.now() - self.last_retry).total_seconds()
        required_wait = backoff_seconds * (2 ** self.retry_count)
        return elapsed >= required_wait
    
    def record_attempt(self, error: Optional[str] = None):
        """Record a retry attempt."""
        self.retry_count += 1
        self.last_retry = datetime.now()
        if error:
            self.last_error = error


class WorkflowAutoResume:
    """
    Automatically detect and resume failed LangGraph workflows.
    
    Features:
    - Background monitoring of PostgreSQL checkpoints
    - Automatic resume with exponential backoff
    - Lock protection prevents concurrent resumes
    - Configurable behavior for different environments
    - Safe for multi-instance deployments
    
    Example - Basic Usage:
        >>> lock_mgr = PostgresLockManager(POSTGRES_CONN)
        >>> 
        >>> def my_resume_func(thread_id: str):
        ...     return execute_data_processing_workflow(
        ...         thread_id=thread_id,
        ...         resume=True
        ...     )
        >>> 
        >>> auto_resume = WorkflowAutoResume(
        ...     postgres_conn=POSTGRES_CONN,
        ...     lock_manager=lock_mgr,
        ...     resume_function=my_resume_func
        ... )
        >>> 
        >>> auto_resume.start()  # Runs in background
    
    Example - Custom Configuration:
        >>> config = AutoResumeConfig(
        ...     check_interval=30,        # Check every 30 seconds
        ...     max_retries=5,            # Try up to 5 times
        ...     backoff_seconds=120,      # Start with 2-minute backoff
        ...     cleanup_old_checkpoints=True  # Auto-cleanup
        ... )
        >>> 
        >>> auto_resume = WorkflowAutoResume(
        ...     postgres_conn=POSTGRES_CONN,
        ...     lock_manager=lock_mgr,
        ...     resume_function=my_resume_func,
        ...     config=config
        ... )
        >>> auto_resume.start()
    """
    
    def __init__(
        self,
        postgres_conn: str,
        lock_manager: PostgresLockManager,
        resume_function: Callable[[str], Any],
        config: Optional[AutoResumeConfig] = None,
        checkpoint_table: str = "checkpoints"
    ):
        """
        Initialize auto-resume system.
        
        Args:
            postgres_conn: PostgreSQL connection string
            lock_manager: PostgresLockManager instance
            resume_function: Function to resume workflows
                            Signature: (thread_id: str) -> Any
            config: Optional AutoResumeConfig for custom behavior
            checkpoint_table: Name of checkpoint table
        """
        self.postgres_conn = postgres_conn
        self.lock_manager = lock_manager
        self.resume_function = resume_function
        self.config = config or AutoResumeConfig()
        
        # Create resume manager
        self.resume_manager = WorkflowResumeManager(
            postgres_conn=postgres_conn,
            lock_manager=lock_manager,
            checkpoint_table=checkpoint_table
        )
        
        # State tracking
        self.retry_trackers: Dict[str, RetryTracker] = {}
        self.running = False
        self.monitor_thread: Optional[threading.Thread] = None
        self.last_cleanup: Optional[datetime] = None
        self._lock = threading.Lock()
        
        # Statistics
        self.stats = {
            "total_detections": 0,
            "total_resumes": 0,
            "successful_resumes": 0,
            "failed_resumes": 0,
            "already_running": 0
        }
        
        logger.info("WorkflowAutoResume initialized")
        logger.info(f"Config: check_interval={self.config.check_interval}s, "
                   f"max_retries={self.config.max_retries}")
    
    def start(self) -> None:
        """
        Start the auto-resume monitor in background thread.
        
        The monitor will:
        1. Check for failed workflows every check_interval seconds
        2. Attempt to resume eligible workflows
        3. Track retry attempts and enforce limits
        4. Optionally cleanup old checkpoints
        """
        if self.running:
            logger.warning("Auto-resume already running")
            return
        
        self.running = True
        self.monitor_thread = threading.Thread(
            target=self._monitor_loop,
            daemon=True,
            name="WorkflowAutoResumeMonitor"
        )
        self.monitor_thread.start()
        
        logger.info("✅ Auto-resume monitor started")
    
    def stop(self) -> None:
        """Stop the auto-resume monitor."""
        if not self.running:
            return
        
        self.running = False
        if self.monitor_thread:
            self.monitor_thread.join(timeout=5)
        
        logger.info("Auto-resume monitor stopped")
    
    def _monitor_loop(self) -> None:
        """Main monitoring loop (runs in background thread)."""
        logger.info("Auto-resume monitor loop started")
        
        while self.running:
            try:
                # 1. Detect failed workflows
                self._detect_and_track_failed()
                
                # 2. Process retry queue
                self._process_retry_queue()
                
                # 3. Cleanup expired trackers
                self._cleanup_expired_trackers()
                
                # 4. Optional: Cleanup old checkpoints
                if self.config.cleanup_old_checkpoints:
                    self._maybe_cleanup_checkpoints()
                
            except Exception as e:
                logger.error(f"Error in auto-resume monitor: {e}", exc_info=True)
            
            # Wait before next check
            time.sleep(self.config.check_interval)
        
        logger.info("Auto-resume monitor loop stopped")
    
    def _detect_and_track_failed(self) -> None:
        """Detect failed workflows and add to tracking."""
        try:
            failed = self.resume_manager.find_failed_workflows(
                min_age_minutes=self.config.min_age_minutes,
                max_age_hours=self.config.max_age_hours
            )
            
            with self._lock:
                for checkpoint in failed:
                    thread_id = checkpoint.thread_id
                    
                    # Skip if already tracking
                    if thread_id in self.retry_trackers:
                        continue
                    
                    # Add new tracker
                    tracker = RetryTracker(
                        thread_id=thread_id,
                        workflow_id=checkpoint.workflow_id or thread_id,
                        first_detected=datetime.now()
                    )
                    
                    self.retry_trackers[thread_id] = tracker
                    self.stats["total_detections"] += 1
                    
                    logger.info(
                        f"Detected failed workflow: {thread_id} "
                        f"(checkpoint: {checkpoint.checkpoint_id})"
                    )
        
        except Exception as e:
            logger.error(f"Error detecting failed workflows: {e}")
    
    def _process_retry_queue(self) -> None:
        """Process retry queue and attempt resumes."""
        with self._lock:
            eligible = [
                tracker for tracker in self.retry_trackers.values()
                if (tracker.can_retry(self.config.max_retries) and
                    tracker.should_retry(self.config.backoff_seconds))
            ]
        
        if not eligible:
            return
        
        logger.info(f"Processing {len(eligible)} workflow(s) for resume")
        
        for tracker in eligible:
            try:
                self._attempt_resume(tracker)
            except Exception as e:
                logger.error(
                    f"Error resuming {tracker.thread_id}: {e}",
                    exc_info=True
                )
    
    def _attempt_resume(self, tracker: RetryTracker) -> None:
        """Attempt to resume a workflow."""
        thread_id = tracker.thread_id
        
        logger.info(
            f"Attempting resume: {thread_id} "
            f"(retry {tracker.retry_count + 1}/{self.config.max_retries})"
        )
        
        self.stats["total_resumes"] += 1
        
        # Attempt resume with lock protection
        result = self.resume_manager.resume_workflow(
            thread_id=thread_id,
            resume_function=self.resume_function,
            blocking=False  # Don't wait for locked workflows
        )
        
        status = result["status"]
        
        with self._lock:
            if status == "success":
                # Success! Remove from tracking
                logger.info(f"✅ Resume successful: {thread_id}")
                self.stats["successful_resumes"] += 1
                del self.retry_trackers[thread_id]
                
            elif status == "already_running":
                # Another instance is handling it
                logger.debug(f"Resume in progress elsewhere: {thread_id}")
                self.stats["already_running"] += 1
                # Don't increment retry count for this
                
            else:
                # Error
                error = result.get("error", "Unknown error")
                logger.error(f"❌ Resume failed: {thread_id} - {error}")
                self.stats["failed_resumes"] += 1
                
                # Record attempt
                tracker.record_attempt(error)
                
                # Check if we should give up
                if not tracker.can_retry(self.config.max_retries):
                    logger.error(
                        f"Max retries ({self.config.max_retries}) exceeded "
                        f"for {thread_id}. Giving up."
                    )
                    del self.retry_trackers[thread_id]
    
    def _cleanup_expired_trackers(self) -> None:
        """Remove trackers that are too old or exhausted."""
        max_age = self.config.max_age_hours * 3600  # Convert to seconds
        
        with self._lock:
            to_remove = []
            for thread_id, tracker in self.retry_trackers.items():
                age = (datetime.now() - tracker.first_detected).total_seconds()
                
                if age > max_age:
                    logger.info(f"Removing expired tracker: {thread_id}")
                    to_remove.append(thread_id)
            
            for thread_id in to_remove:
                del self.retry_trackers[thread_id]
    
    def _maybe_cleanup_checkpoints(self) -> None:
        """Cleanup old checkpoints if interval has passed."""
        if self.last_cleanup is None:
            self.last_cleanup = datetime.now()
            return
        
        hours_since_cleanup = (
            (datetime.now() - self.last_cleanup).total_seconds() / 3600
        )
        
        if hours_since_cleanup < self.config.cleanup_interval_hours:
            return
        
        logger.info("Running checkpoint cleanup...")
        
        try:
            result = self.resume_manager.cleanup_old_checkpoints(
                days=self.config.cleanup_days,
                dry_run=False
            )
            
            logger.info(
                f"Cleaned up {result['count']} checkpoint(s) "
                f"older than {self.config.cleanup_days} days"
            )
            
            self.last_cleanup = datetime.now()
            
        except Exception as e:
            logger.error(f"Error during checkpoint cleanup: {e}")
    
    def get_status(self) -> Dict[str, Any]:
        """
        Get current status of auto-resume system.
        
        Returns:
            Dict with running status, statistics, and tracked workflows
        """
        with self._lock:
            return {
                "running": self.running,
                "config": {
                    "check_interval": self.config.check_interval,
                    "max_retries": self.config.max_retries,
                    "backoff_seconds": self.config.backoff_seconds
                },
                "tracked_workflows": len(self.retry_trackers),
                "statistics": self.stats.copy(),
                "workflows": [
                    {
                        "thread_id": t.thread_id,
                        "workflow_id": t.workflow_id,
                        "retry_count": t.retry_count,
                        "max_retries": self.config.max_retries,
                        "first_detected": t.first_detected.isoformat(),
                        "last_retry": t.last_retry.isoformat() if t.last_retry else None,
                        "last_error": t.last_error
                    }
                    for t in self.retry_trackers.values()
                ]
            }
    
    def pause(self) -> None:
        """Pause auto-resume (stop monitoring, keep state)."""
        if self.running:
            self.running = False
            logger.info("Auto-resume paused")
    
    def resume(self) -> None:
        """Resume auto-resume (restart monitoring)."""
        if not self.running:
            self.start()
            logger.info("Auto-resume resumed")
    
    def reset_statistics(self) -> None:
        """Reset statistics counters."""
        with self._lock:
            self.stats = {
                "total_detections": 0,
                "total_resumes": 0,
                "successful_resumes": 0,
                "failed_resumes": 0,
                "already_running": 0
            }
        logger.info("Statistics reset")
    
    def __enter__(self):
        """Context manager support."""
        self.start()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager cleanup."""
        self.stop()
        return False

