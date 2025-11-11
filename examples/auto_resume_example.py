#!/usr/bin/env python3
"""
Auto-Resume Example

Demonstrates how to use WorkflowAutoResume for automatic detection
and resume of failed workflows with configurable behavior.

IMPORTANT: Lock Protection
---------------------------
The @with_workflow_lock decorator is used AUTOMATICALLY by the framework!
You don't need to add it yourself - just pass your resume function to
WorkflowAutoResume and the framework handles lock protection internally.

See Example 2 below for details on how the decorator is used internally.
"""

import os
import sys
import logging
import time
import signal
from dotenv import load_dotenv

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from framework import (
    PostgresLockManager,
    create_lock_manager_with_retry,
    WorkflowAutoResume,
    AutoResumeConfig
)
from workflows.data_processing_workflow import execute_data_processing_workflow

# Load environment
load_dotenv()

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configuration
POSTGRES_CONN = os.getenv(
    "POSTGRES_CONNECTION",
    "postgresql://user:password@localhost:5432/langgraph_db"
)

# Global auto-resume instance for cleanup
auto_resume = None


def cleanup(signum=None, frame=None):
    """Cleanup on shutdown."""
    logger.info("\nShutting down...")
    if auto_resume:
        auto_resume.stop()
    sys.exit(0)


def main():
    """Demonstrate auto-resume functionality."""
    global auto_resume
    
    print("\n" + "=" * 70)
    print("Auto-Resume Example")
    print("=" * 70 + "\n")
    
    # Setup signal handlers
    signal.signal(signal.SIGTERM, cleanup)
    signal.signal(signal.SIGINT, cleanup)
    
    # Create lock manager with retry
    logger.info("Creating lock manager...")
    lock_mgr = create_lock_manager_with_retry(POSTGRES_CONN)
    
    # ======================================================================
    # Example 1: Basic Auto-Resume (Default Configuration)
    # ======================================================================
    print("\n1️⃣  Basic Auto-Resume with Default Configuration")
    print("-" * 70)
    
    def my_resume_function(thread_id: str):
        """
        Resume function called automatically when failed workflow is detected.
        
        NOTE: Lock protection is handled AUTOMATICALLY by the framework!
        The WorkflowResumeManager internally uses @with_workflow_lock decorator
        to ensure only ONE instance can resume each workflow.
        
        You don't need to add the decorator yourself - just provide this function.
        """
        logger.info(f"🔄 Auto-resuming workflow: {thread_id}")
        
        result = execute_data_processing_workflow(
            workflow_id="data_processing",
            data=None,
            checkpoint_connection_string=POSTGRES_CONN,
            thread_id=thread_id,
            resume=True
        )
        
        logger.info(f"✅ Auto-resume completed for {thread_id}")
        return result
    
    print("\nStarting auto-resume with default config:")
    print("  - Check interval: 60 seconds")
    print("  - Max retries: 3")
    print("  - Backoff: 60s, 120s, 240s (exponential)")
    print("  - Lock protection: ✅ AUTOMATIC (handled by framework)")
    
    auto_resume = WorkflowAutoResume(
        postgres_conn=POSTGRES_CONN,
        lock_manager=lock_mgr,
        resume_function=my_resume_function
        # The framework automatically wraps your resume_function with
        # @with_workflow_lock to prevent concurrent resumes!
    )
    
    auto_resume.start()
    print("\n✅ Auto-resume started in background!")
    
    # Let it run for a bit
    print("\nMonitoring for 30 seconds...")
    time.sleep(30)
    
    # Check status
    status = auto_resume.get_status()
    print("\n📊 Auto-Resume Status:")
    print(f"   Running: {status['running']}")
    print(f"   Tracked workflows: {status['tracked_workflows']}")
    print(f"   Total detections: {status['statistics']['total_detections']}")
    print(f"   Successful resumes: {status['statistics']['successful_resumes']}")
    
    # Stop for next example
    auto_resume.stop()
    
    # ======================================================================
    # Example 2: Explicit Decorator Usage (Advanced)
    # ======================================================================
    print("\n\n2️⃣  Understanding Lock Protection (How It Works)")
    print("-" * 70)
    
    print("\nThe framework uses @with_workflow_lock internally like this:")
    print("""
    # Inside WorkflowResumeManager.resume_workflow():
    
    @with_workflow_lock(
        self.lock_manager,
        workflow_id=f"resume_{thread_id}",
        blocking=False,
        on_locked="raise"
    )
    def _do_resume():
        return resume_function(thread_id)
    
    # This ensures only ONE instance can resume each workflow!
    """)
    
    print("\nIf you wanted to add your own decorator wrapper, you could:")
    
    from framework import with_workflow_lock, WorkflowAlreadyRunningError
    
    def my_custom_resume_with_explicit_lock(thread_id: str):
        """
        Example showing explicit decorator usage.
        
        NOTE: This is NOT necessary! The framework already does this internally.
        This is just for educational purposes.
        """
        
        @with_workflow_lock(
            lock_mgr,
            workflow_id=f"custom_resume_{thread_id}",
            blocking=False,
            on_locked="raise"
        )
        def _do_custom_resume():
            logger.info(f"🔄 Custom resume with explicit lock: {thread_id}")
            return execute_data_processing_workflow(
                workflow_id="data_processing",
                data=None,
                checkpoint_connection_string=POSTGRES_CONN,
                thread_id=thread_id,
                resume=True
            )
        
        try:
            return _do_custom_resume()
        except WorkflowAlreadyRunningError:
            logger.warning(f"Already resuming: {thread_id}")
            return None
    
    print("✅ Both approaches work - framework handles it automatically!")
    
    # ======================================================================
    # Example 3: Custom Configuration
    # ======================================================================
    print("\n\n3️⃣  Auto-Resume with Custom Configuration")
    print("-" * 70)
    
    config = AutoResumeConfig(
        check_interval=30,         # Check every 30 seconds (faster)
        min_age_minutes=3,         # Consider failed after 3 minutes
        max_age_hours=48,          # Look back 48 hours
        max_retries=5,             # Try up to 5 times
        backoff_seconds=120,       # Start with 2-minute backoff
        cleanup_old_checkpoints=True,  # Enable auto-cleanup
        cleanup_days=7,            # Keep checkpoints for 7 days
        cleanup_interval_hours=24  # Cleanup daily
    )
    
    print("\nCustom Configuration:")
    print(f"  - Check interval: {config.check_interval}s")
    print(f"  - Max retries: {config.max_retries}")
    print(f"  - Min age: {config.min_age_minutes} minutes")
    print(f"  - Auto-cleanup: {config.cleanup_old_checkpoints}")
    
    auto_resume = WorkflowAutoResume(
        postgres_conn=POSTGRES_CONN,
        lock_manager=lock_mgr,
        resume_function=my_resume_function,
        config=config
    )
    
    auto_resume.start()
    print("\n✅ Auto-resume started with custom config!")
    
    # ======================================================================
    # Example 4: Monitoring and Statistics
    # ======================================================================
    print("\n\n4️⃣  Monitoring Auto-Resume Activity")
    print("-" * 70)
    
    print("\nRunning for 2 minutes, showing status every 30 seconds...")
    print("(Press Ctrl+C to stop)\n")
    
    try:
        for i in range(4):  # 4 x 30s = 2 minutes
            time.sleep(30)
            
            status = auto_resume.get_status()
            
            print(f"\n⏰ Status Update #{i+1}:")
            print(f"   Tracked workflows: {status['tracked_workflows']}")
            print(f"   Total detections: {status['statistics']['total_detections']}")
            print(f"   Resume attempts: {status['statistics']['total_resumes']}")
            print(f"   Successful: {status['statistics']['successful_resumes']}")
            print(f"   Failed: {status['statistics']['failed_resumes']}")
            print(f"   Already running: {status['statistics']['already_running']}")
            
            # Show tracked workflows
            if status['workflows']:
                print(f"\n   Currently tracked workflows:")
                for wf in status['workflows']:
                    print(f"     - {wf['thread_id']}")
                    print(f"       Retries: {wf['retry_count']}/{wf['max_retries']}")
                    if wf['last_error']:
                        print(f"       Last error: {wf['last_error'][:50]}...")
    
    except KeyboardInterrupt:
        print("\n\nInterrupted by user")
    
    # ======================================================================
    # Example 5: Context Manager Pattern
    # ======================================================================
    print("\n\n5️⃣  Using Context Manager Pattern")
    print("-" * 70)
    
    print("\nAuto-resume with automatic cleanup:")
    
    with WorkflowAutoResume(
        postgres_conn=POSTGRES_CONN,
        lock_manager=lock_mgr,
        resume_function=my_resume_function,
        config=AutoResumeConfig(check_interval=30)
    ) as auto:
        print("✅ Auto-resume started (will auto-cleanup on exit)")
        
        # Do some work
        time.sleep(60)
        
        # Get final status
        status = auto.get_status()
        print(f"\n📊 Final Status:")
        print(f"   Detections: {status['statistics']['total_detections']}")
        print(f"   Successful: {status['statistics']['successful_resumes']}")
    
    print("✅ Auto-resume automatically stopped and cleaned up!")
    
    # ======================================================================
    # Example 6: Production Pattern
    # ======================================================================
    print("\n\n6️⃣  Production-Ready Pattern")
    print("-" * 70)
    
    print("\nThis is how you'd use auto-resume in production:")
    print("""
    # production_app.py
    
    from framework import (
        create_lock_manager_with_retry,
        WorkflowAutoResume,
        AutoResumeConfig
    )
    import atexit
    import signal
    
    # Initialize
    lock_mgr = create_lock_manager_with_retry(POSTGRES_CONN)
    
    config = AutoResumeConfig(
        check_interval=60,
        max_retries=5,
        cleanup_old_checkpoints=True
    )
    
    auto_resume = WorkflowAutoResume(
        postgres_conn=POSTGRES_CONN,
        lock_manager=lock_mgr,
        resume_function=my_resume_func,
        config=config
    )
    
    # Start auto-resume
    auto_resume.start()
    
    # Register cleanup
    atexit.register(auto_resume.stop)
    signal.signal(signal.SIGTERM, lambda s, f: auto_resume.stop())
    
    # Your application runs...
    # Auto-resume works in background automatically!
    
    logger.info("Application running with auto-resume enabled")
    """)
    
    print("\n" + "=" * 70)
    print("✅ Auto-Resume Example Complete!")
    print("=" * 70 + "\n")
    
    print("Key Takeaways:")
    print("  1. Auto-resume runs in a background thread")
    print("  2. Uses advisory locks to prevent duplicate resumes")
    print("  3. Exponential backoff prevents retry storms")
    print("  4. Configurable for different environments")
    print("  5. Safe for multi-instance deployments")
    print("  6. No manual intervention required!")
    
    # Cleanup
    if auto_resume and auto_resume.running:
        auto_resume.stop()
    lock_mgr.close()


if __name__ == "__main__":
    main()

