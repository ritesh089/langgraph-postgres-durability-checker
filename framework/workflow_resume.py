"""
Workflow Resume Module

Provides safe resume functionality for LangGraph workflows with PostgreSQL checkpointing.
Includes lock protection to prevent concurrent resume attempts.
"""

import logging
import psycopg2
from typing import Optional, List, Dict, Callable, Any
from datetime import datetime, timedelta
from dataclasses import dataclass
from .lock_manager import PostgresLockManager
from .workflow_executor import with_workflow_lock, WorkflowAlreadyRunningError

logger = logging.getLogger(__name__)


@dataclass
class WorkflowCheckpoint:
    """Represents a workflow checkpoint."""
    thread_id: str
    checkpoint_id: str
    workflow_id: Optional[str]
    created_at: datetime
    updated_at: datetime
    is_complete: bool
    
    def __str__(self) -> str:
        status = "✅ Complete" if self.is_complete else "⚠️ Incomplete"
        return (
            f"Checkpoint(thread_id={self.thread_id}, "
            f"checkpoint={self.checkpoint_id}, "
            f"status={status})"
        )


class WorkflowResumeManager:
    """
    Manages safe resume operations for LangGraph workflows.
    
    Features:
    - Detect failed/incomplete workflows from PostgreSQL checkpoints
    - Safe resume with advisory lock protection
    - Prevent concurrent resume attempts
    - Track resume attempts and status
    
    Example:
        >>> lock_mgr = PostgresLockManager(POSTGRES_CONN)
        >>> resume_mgr = WorkflowResumeManager(
        ...     postgres_conn=POSTGRES_CONN,
        ...     lock_manager=lock_mgr
        ... )
        >>> 
        >>> # Find failed workflows
        >>> failed = resume_mgr.find_failed_workflows()
        >>> 
        >>> # Resume one
        >>> result = resume_mgr.resume_workflow(
        ...     thread_id=failed[0].thread_id,
        ...     resume_function=my_resume_func
        ... )
    """
    
    def __init__(
        self,
        postgres_conn: str,
        lock_manager: PostgresLockManager,
        checkpoint_table: str = "checkpoints"
    ):
        """
        Initialize the resume manager.
        
        Args:
            postgres_conn: PostgreSQL connection string
            lock_manager: PostgresLockManager instance for concurrency control
            checkpoint_table: Name of the checkpoint table (default: "checkpoints")
        """
        self.postgres_conn = postgres_conn
        self.lock_manager = lock_manager
        self.checkpoint_table = checkpoint_table
        
        logger.info("WorkflowResumeManager initialized")
    
    def find_failed_workflows(
        self,
        min_age_minutes: int = 5,
        max_age_hours: int = 24
    ) -> List[WorkflowCheckpoint]:
        """
        Find workflows that appear to have failed.
        
        A workflow is considered failed if:
        - It has checkpoints but is not complete (no END state)
        - It hasn't been updated recently (likely crashed)
        - It was created within a reasonable timeframe (not ancient)
        
        Args:
            min_age_minutes: Minimum minutes since last update (default: 5)
            max_age_hours: Maximum hours since creation (default: 24)
            
        Returns:
            List of WorkflowCheckpoint objects for failed workflows
            
        Example:
            >>> failed = resume_mgr.find_failed_workflows(
            ...     min_age_minutes=10,  # Not updated in 10+ minutes
            ...     max_age_hours=48     # Created in last 48 hours
            ... )
        """
        conn = None
        cursor = None
        
        try:
            conn = psycopg2.connect(self.postgres_conn)
            cursor = conn.cursor()
            
            query = f"""
                SELECT 
                    thread_id,
                    checkpoint_id,
                    created_at,
                    updated_at
                FROM {self.checkpoint_table}
                WHERE 
                    -- Not at END state (incomplete)
                    checkpoint_id NOT LIKE '%END%'
                    AND checkpoint_id NOT LIKE '%end%'
                    -- Not updated recently (likely failed)
                    AND updated_at < NOW() - INTERVAL '{min_age_minutes} minutes'
                    -- Not too old (reasonable timeframe)
                    AND created_at > NOW() - INTERVAL '{max_age_hours} hours'
                ORDER BY updated_at DESC
            """
            
            cursor.execute(query)
            results = cursor.fetchall()
            
            checkpoints = []
            for row in results:
                thread_id = row[0]
                checkpoint_id = row[1]
                created_at = row[2]
                updated_at = row[3]
                
                # Extract workflow_id from thread_id (common pattern: workflow_id_uuid)
                workflow_id = thread_id.split('_')[0] if '_' in thread_id else None
                
                checkpoint = WorkflowCheckpoint(
                    thread_id=thread_id,
                    checkpoint_id=checkpoint_id,
                    workflow_id=workflow_id,
                    created_at=created_at,
                    updated_at=updated_at,
                    is_complete=False
                )
                
                checkpoints.append(checkpoint)
            
            logger.info(f"Found {len(checkpoints)} failed workflow(s)")
            return checkpoints
            
        except Exception as e:
            logger.error(f"Error finding failed workflows: {e}")
            raise
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()
    
    def get_checkpoint_status(self, thread_id: str) -> Optional[WorkflowCheckpoint]:
        """
        Get the current checkpoint status for a workflow.
        
        Args:
            thread_id: Thread ID of the workflow
            
        Returns:
            WorkflowCheckpoint object or None if not found
        """
        conn = None
        cursor = None
        
        try:
            conn = psycopg2.connect(self.postgres_conn)
            cursor = conn.cursor()
            
            cursor.execute(
                f"""
                SELECT 
                    thread_id,
                    checkpoint_id,
                    created_at,
                    updated_at
                FROM {self.checkpoint_table}
                WHERE thread_id = %s
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (thread_id,)
            )
            
            row = cursor.fetchone()
            if not row:
                return None
            
            checkpoint_id = row[1]
            is_complete = 'END' in checkpoint_id or 'end' in checkpoint_id
            
            workflow_id = thread_id.split('_')[0] if '_' in thread_id else None
            
            return WorkflowCheckpoint(
                thread_id=thread_id,
                checkpoint_id=checkpoint_id,
                workflow_id=workflow_id,
                created_at=row[2],
                updated_at=row[3],
                is_complete=is_complete
            )
            
        except Exception as e:
            logger.error(f"Error getting checkpoint status: {e}")
            raise
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()
    
    def resume_workflow(
        self,
        thread_id: str,
        resume_function: Callable[[str], Any],
        blocking: bool = False,
        timeout_seconds: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Safely resume a workflow with lock protection.
        
        This method:
        1. Acquires an advisory lock to prevent concurrent resumes
        2. Calls the provided resume function
        3. Releases the lock automatically
        4. Returns status information
        
        Args:
            thread_id: Thread ID of the workflow to resume
            resume_function: Function to call to resume workflow
                            Signature: (thread_id: str) -> Any
            blocking: If True, wait for lock. If False, fail immediately if locked
            timeout_seconds: Optional timeout for lock acquisition
            
        Returns:
            Dict with status, thread_id, and result/error
            
        Raises:
            WorkflowAlreadyRunningError: If blocking=False and lock is held
            
        Example:
            >>> def my_resume(thread_id: str):
            ...     return execute_data_processing_workflow(
            ...         thread_id=thread_id,
            ...         resume=True
            ...     )
            >>> 
            >>> result = resume_mgr.resume_workflow(
            ...     thread_id="run_001",
            ...     resume_function=my_resume
            ... )
        """
        lock_id = f"resume_{thread_id}"
        
        @with_workflow_lock(
            self.lock_manager,
            workflow_id=lock_id,
            blocking=blocking,
            timeout_seconds=timeout_seconds,
            on_locked="raise"
        )
        def _do_resume():
            logger.info(f"Resuming workflow: {thread_id}")
            
            # Get current status before resume
            before = self.get_checkpoint_status(thread_id)
            if before:
                logger.info(f"Current checkpoint: {before.checkpoint_id}")
            
            # Call user-provided resume function
            result = resume_function(thread_id)
            
            # Verify completion
            after = self.get_checkpoint_status(thread_id)
            
            return {
                "result": result,
                "before_checkpoint": before.checkpoint_id if before else None,
                "after_checkpoint": after.checkpoint_id if after else None,
                "completed": after.is_complete if after else False
            }
        
        try:
            resume_data = _do_resume()
            
            logger.info(f"✅ Resume successful for {thread_id}")
            
            return {
                "status": "success",
                "thread_id": thread_id,
                **resume_data
            }
            
        except WorkflowAlreadyRunningError:
            logger.warning(f"⚠️ Workflow {thread_id} already being resumed")
            return {
                "status": "already_running",
                "thread_id": thread_id,
                "message": "Another process is already resuming this workflow"
            }
            
        except Exception as e:
            logger.error(f"❌ Resume failed for {thread_id}: {e}")
            return {
                "status": "error",
                "thread_id": thread_id,
                "error": str(e)
            }
    
    def resume_all_failed(
        self,
        resume_function: Callable[[str], Any],
        min_age_minutes: int = 5,
        max_age_hours: int = 24,
        max_concurrent: int = 1
    ) -> Dict[str, Any]:
        """
        Find and resume all failed workflows.
        
        Args:
            resume_function: Function to call to resume each workflow
            min_age_minutes: Minimum age for failed detection
            max_age_hours: Maximum age for failed detection
            max_concurrent: Maximum concurrent resume operations (default: 1)
            
        Returns:
            Dict with summary statistics
            
        Example:
            >>> results = resume_mgr.resume_all_failed(
            ...     resume_function=my_resume_func,
            ...     max_concurrent=3
            ... )
            >>> print(f"Resumed {results['success_count']} workflows")
        """
        # Find failed workflows
        failed = self.find_failed_workflows(min_age_minutes, max_age_hours)
        
        if not failed:
            logger.info("No failed workflows found")
            return {
                "total": 0,
                "success": 0,
                "already_running": 0,
                "errors": 0,
                "results": []
            }
        
        logger.info(f"Found {len(failed)} failed workflow(s), attempting resume...")
        
        results = []
        stats = {
            "success": 0,
            "already_running": 0,
            "errors": 0
        }
        
        for checkpoint in failed:
            result = self.resume_workflow(
                thread_id=checkpoint.thread_id,
                resume_function=resume_function,
                blocking=False  # Don't wait for locked workflows
            )
            
            results.append(result)
            
            # Update stats
            status = result["status"]
            if status == "success":
                stats["success"] += 1
            elif status == "already_running":
                stats["already_running"] += 1
            else:
                stats["errors"] += 1
        
        summary = {
            "total": len(failed),
            **stats,
            "results": results
        }
        
        logger.info(
            f"Resume summary: {stats['success']} succeeded, "
            f"{stats['already_running']} already running, "
            f"{stats['errors']} errors"
        )
        
        return summary
    
    def verify_completion(self, thread_id: str) -> bool:
        """
        Verify that a workflow has completed successfully.
        
        Args:
            thread_id: Thread ID to check
            
        Returns:
            True if workflow is complete, False otherwise
        """
        checkpoint = self.get_checkpoint_status(thread_id)
        
        if not checkpoint:
            logger.warning(f"No checkpoint found for {thread_id}")
            return False
        
        if checkpoint.is_complete:
            logger.info(f"✅ Workflow {thread_id} is complete")
        else:
            logger.info(
                f"⚠️ Workflow {thread_id} incomplete "
                f"(checkpoint: {checkpoint.checkpoint_id})"
            )
        
        return checkpoint.is_complete
    
    def cleanup_old_checkpoints(
        self,
        days: int = 7,
        dry_run: bool = True
    ) -> Dict[str, Any]:
        """
        Clean up old checkpoint data.
        
        Args:
            days: Delete checkpoints older than this many days
            dry_run: If True, only count what would be deleted
            
        Returns:
            Dict with count of deleted/would-be-deleted checkpoints
            
        Example:
            >>> # See what would be deleted
            >>> result = resume_mgr.cleanup_old_checkpoints(days=30, dry_run=True)
            >>> print(f"Would delete {result['count']} checkpoints")
            >>> 
            >>> # Actually delete
            >>> result = resume_mgr.cleanup_old_checkpoints(days=30, dry_run=False)
        """
        conn = None
        cursor = None
        
        try:
            conn = psycopg2.connect(self.postgres_conn)
            cursor = conn.cursor()
            
            # Count old checkpoints
            cursor.execute(
                f"""
                SELECT COUNT(*)
                FROM {self.checkpoint_table}
                WHERE created_at < NOW() - INTERVAL '{days} days'
                """
            )
            count = cursor.fetchone()[0]
            
            if dry_run:
                logger.info(f"Would delete {count} checkpoint(s) older than {days} days")
                return {
                    "dry_run": True,
                    "count": count,
                    "days": days
                }
            
            # Actually delete
            cursor.execute(
                f"""
                DELETE FROM {self.checkpoint_table}
                WHERE created_at < NOW() - INTERVAL '{days} days'
                """
            )
            conn.commit()
            
            logger.info(f"Deleted {count} checkpoint(s) older than {days} days")
            
            return {
                "dry_run": False,
                "count": count,
                "days": days
            }
            
        except Exception as e:
            logger.error(f"Error cleaning up checkpoints: {e}")
            if conn:
                conn.rollback()
            raise
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()

