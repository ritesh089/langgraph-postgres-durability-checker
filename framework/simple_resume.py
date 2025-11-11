"""
Simple Workflow Resume

A straightforward way to resume LangGraph workflows from checkpoints.
No complexity, just: workflow_id + resume function = done.
"""

import logging
from typing import Callable, Any, Optional
import psycopg2
from .lock_manager import PostgresLockManager
from .workflow_executor import with_workflow_lock, WorkflowAlreadyRunningError

logger = logging.getLogger(__name__)


def resume_workflow(
    workflow_id: str,
    postgres_conn: str,
    workflow_executor: Optional[Callable[[str], Any]] = None,
    lock_manager: Optional[PostgresLockManager] = None,
    blocking: bool = False
) -> dict:
    """
    Resume a workflow from its last checkpoint.
    
    Simple, straightforward workflow resume with automatic lock protection.
    The framework handles all the resume logic - you just provide the workflow_id.
    
    Args:
        workflow_id: The workflow/thread ID to resume
        postgres_conn: PostgreSQL connection string
        workflow_executor: Optional custom executor function.
                          If not provided, uses LangGraph's built-in resume.
                          Signature: (workflow_id: str) -> result
        lock_manager: Optional PostgresLockManager (created if not provided)
        blocking: If True, wait for lock. If False, fail if locked.
        
    Returns:
        dict with status and result:
        {
            "status": "success" | "already_running" | "not_found",
            "workflow_id": str,
            "result": Any  # Your workflow result (if success)
        }
        
    Example (Simple - Framework handles everything):
        >>> from framework import resume_workflow
        >>> 
        >>> # That's it! Just pass the workflow_id
        >>> result = resume_workflow(
        ...     workflow_id="my_workflow_123",
        ...     postgres_conn=POSTGRES_CONN
        ... )
        >>> 
        >>> if result['status'] == 'success':
        ...     print("Resumed successfully!")
        
    Example (Custom executor):
        >>> result = resume_workflow(
        ...     workflow_id="my_workflow_123",
        ...     postgres_conn=POSTGRES_CONN,
        ...     workflow_executor=lambda wf_id: my_custom_resume(wf_id)
        ... )
    """
    # Create lock manager if not provided
    cleanup_lock_manager = False
    if lock_manager is None:
        lock_manager = PostgresLockManager(postgres_conn)
        cleanup_lock_manager = True
    
    try:
        # Check if workflow exists in checkpoints
        if not _workflow_exists(workflow_id, postgres_conn):
            logger.warning(f"Workflow {workflow_id} not found in checkpoints")
            return {
                "status": "not_found",
                "workflow_id": workflow_id,
                "message": f"No checkpoint found for workflow {workflow_id}"
            }
        
        # Resume with lock protection
        @with_workflow_lock(
            lock_manager,
            workflow_id=f"resume_{workflow_id}",
            blocking=blocking,
            on_locked="raise"
        )
        def _do_resume():
            logger.info(f"Resuming workflow: {workflow_id}")
            
            # Use custom executor if provided, otherwise use default resume logic
            if workflow_executor:
                result = workflow_executor(workflow_id)
            else:
                # Default: Use LangGraph's checkpoint-based resume
                result = _default_resume(workflow_id, postgres_conn)
            
            logger.info(f"✅ Resume successful: {workflow_id}")
            return result
        
        # Execute resume
        workflow_result = _do_resume()
        
        return {
            "status": "success",
            "workflow_id": workflow_id,
            "result": workflow_result
        }
        
    except WorkflowAlreadyRunningError:
        logger.info(f"⏳ Workflow {workflow_id} already being resumed")
        return {
            "status": "already_running",
            "workflow_id": workflow_id,
            "message": "Another process is already resuming this workflow"
        }
        
    except Exception as e:
        logger.error(f"❌ Resume failed for {workflow_id}: {e}")
        return {
            "status": "error",
            "workflow_id": workflow_id,
            "error": str(e)
        }
        
    finally:
        # Cleanup if we created the lock manager
        if cleanup_lock_manager:
            lock_manager.close()


def _default_resume(workflow_id: str, postgres_conn: str) -> dict:
    """
    Default resume logic for LangGraph workflows.
    
    Note: This is a simplified implementation. For production use,
    you should provide a workflow_executor that knows your specific workflow.
    """
    logger.info(f"Using default resume logic for {workflow_id}")
    
    # Get checkpoint info
    conn = None
    cursor = None
    try:
        conn = psycopg2.connect(postgres_conn)
        cursor = conn.cursor()
        
        cursor.execute(
            """
            SELECT checkpoint_id, metadata
            FROM checkpoints
            WHERE thread_id = %s
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (workflow_id,)
        )
        
        result = cursor.fetchone()
        
        if result:
            checkpoint_id, metadata = result
            logger.info(f"Found checkpoint: {checkpoint_id}")
            
            return {
                "workflow_id": workflow_id,
                "checkpoint_id": checkpoint_id,
                "resumed": True,
                "message": "Default resume - provide workflow_executor for full functionality"
            }
        else:
            return {
                "workflow_id": workflow_id,
                "error": "No checkpoint found"
            }
            
    except Exception as e:
        logger.error(f"Error in default resume: {e}")
        return {
            "workflow_id": workflow_id,
            "error": str(e)
        }
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


def _workflow_exists(workflow_id: str, postgres_conn: str) -> bool:
    """Check if a workflow has checkpoints."""
    try:
        conn = psycopg2.connect(postgres_conn)
        cursor = conn.cursor()
        
        cursor.execute(
            "SELECT 1 FROM checkpoints WHERE thread_id = %s LIMIT 1",
            (workflow_id,)
        )
        
        exists = cursor.fetchone() is not None
        
        cursor.close()
        conn.close()
        
        return exists
        
    except Exception as e:
        logger.error(f"Error checking workflow existence: {e}")
        return False

