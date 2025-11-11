#!/usr/bin/env python3
"""
Safe Resume Workflow Example

Demonstrates how to use the WorkflowResumeManager for safe manual resume
of failed LangGraph workflows.
"""

import os
import sys
import logging
from dotenv import load_dotenv

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from framework import (
    PostgresLockManager,
    create_lock_manager_with_retry,
    WorkflowResumeManager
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


def main():
    """Demonstrate safe resume functionality."""
    print("\n" + "=" * 70)
    print("Safe Workflow Resume Example")
    print("=" * 70 + "\n")
    
    # Create lock manager with retry
    logger.info("Creating lock manager...")
    lock_mgr = create_lock_manager_with_retry(POSTGRES_CONN)
    
    # Create resume manager
    logger.info("Creating resume manager...")
    resume_mgr = WorkflowResumeManager(
        postgres_conn=POSTGRES_CONN,
        lock_manager=lock_mgr
    )
    
    try:
        # ======================================================================
        # Example 1: Find Failed Workflows
        # ======================================================================
        print("\n1️⃣  Finding failed workflows...")
        print("-" * 70)
        
        failed = resume_mgr.find_failed_workflows(
            min_age_minutes=5,   # Not updated in 5+ minutes
            max_age_hours=24     # Created in last 24 hours
        )
        
        if not failed:
            print("✅ No failed workflows found!")
            print("\nTo test resume functionality:")
            print("1. Start a workflow: python examples/basic_usage.py")
            print("2. Kill it mid-execution (Ctrl+C)")
            print("3. Run this script again")
            return
        
        print(f"\nFound {len(failed)} failed workflow(s):")
        for i, checkpoint in enumerate(failed, 1):
            print(f"\n  {i}. Thread ID: {checkpoint.thread_id}")
            print(f"     Workflow ID: {checkpoint.workflow_id}")
            print(f"     Last Checkpoint: {checkpoint.checkpoint_id}")
            print(f"     Updated: {checkpoint.updated_at}")
            print(f"     Age: {checkpoint.updated_at.strftime('%Y-%m-%d %H:%M:%S')}")
        
        # ======================================================================
        # Example 2: Resume a Single Workflow
        # ======================================================================
        print("\n\n2️⃣  Resuming first failed workflow...")
        print("-" * 70)
        
        thread_id = failed[0].thread_id
        
        def my_resume_function(tid: str):
            """Custom resume function for your workflow."""
            return execute_data_processing_workflow(
                workflow_id="data_processing",
                data=None,  # Not needed for resume
                checkpoint_connection_string=POSTGRES_CONN,
                thread_id=tid,
                resume=True  # Resume from checkpoint!
            )
        
        result = resume_mgr.resume_workflow(
            thread_id=thread_id,
            resume_function=my_resume_function,
            blocking=False  # Don't wait if another instance is resuming
        )
        
        print(f"\n📊 Resume Result:")
        print(f"   Status: {result['status']}")
        print(f"   Thread ID: {result['thread_id']}")
        
        if result['status'] == 'success':
            print(f"   ✅ Resume successful!")
            print(f"   Before checkpoint: {result.get('before_checkpoint')}")
            print(f"   After checkpoint: {result.get('after_checkpoint')}")
            print(f"   Completed: {result.get('completed')}")
        elif result['status'] == 'already_running':
            print(f"   ⏳ Another instance is already resuming this workflow")
        else:
            print(f"   ❌ Error: {result.get('error')}")
        
        # ======================================================================
        # Example 3: Verify Completion
        # ======================================================================
        print("\n\n3️⃣  Verifying workflow completion...")
        print("-" * 70)
        
        is_complete = resume_mgr.verify_completion(thread_id)
        
        if is_complete:
            print(f"✅ Workflow {thread_id} completed successfully!")
        else:
            print(f"⚠️  Workflow {thread_id} is still incomplete")
        
        # ======================================================================
        # Example 4: Resume All Failed Workflows
        # ======================================================================
        if len(failed) > 1:
            print("\n\n4️⃣  Resuming all failed workflows...")
            print("-" * 70)
            
            summary = resume_mgr.resume_all_failed(
                resume_function=my_resume_function,
                min_age_minutes=5,
                max_age_hours=24
            )
            
            print(f"\n📊 Resume Summary:")
            print(f"   Total workflows: {summary['total']}")
            print(f"   ✅ Successful: {summary['success']}")
            print(f"   ⏳ Already running: {summary['already_running']}")
            print(f"   ❌ Errors: {summary['errors']}")
        
        # ======================================================================
        # Example 5: Checkpoint Status
        # ======================================================================
        print("\n\n5️⃣  Getting checkpoint status...")
        print("-" * 70)
        
        status = resume_mgr.get_checkpoint_status(thread_id)
        if status:
            print(f"\n{status}")
        else:
            print(f"No checkpoint found for {thread_id}")
        
        print("\n" + "=" * 70)
        print("✅ Safe Resume Example Complete!")
        print("=" * 70 + "\n")
        
    except Exception as e:
        logger.error(f"Error: {e}", exc_info=True)
        raise
        
    finally:
        # Cleanup
        lock_mgr.close()


if __name__ == "__main__":
    main()

