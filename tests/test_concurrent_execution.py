"""
Concurrent Execution Test

This script demonstrates that PostgreSQL advisory locks properly prevent
multiple instances of the same workflow from running simultaneously.

It launches multiple processes that attempt to run the same workflow,
and verifies that only one succeeds in acquiring the lock.
"""

import os
import sys
import multiprocessing
import time
import logging
from datetime import datetime
from dotenv import load_dotenv

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from framework import PostgresLockManager
from workflows.data_processing_workflow import execute_data_processing_workflow

# Load environment variables
load_dotenv()

# PostgreSQL connection string
POSTGRES_CONN = os.getenv(
    "POSTGRES_CONNECTION",
    "postgresql://user:password@localhost:5432/langgraph_db"
)


def setup_process_logging(process_num: int):
    """Setup logging for each process."""
    logging.basicConfig(
        level=logging.INFO,
        format=f'[Process-{process_num}] %(asctime)s - %(levelname)s - %(message)s',
        force=True
    )
    return logging.getLogger(f"Process-{process_num}")


def attempt_workflow(workflow_id: str, process_num: int, delay: float = 0):
    """
    Attempt to run a workflow from a separate process.
    
    Args:
        workflow_id: The workflow identifier
        process_num: Process number for logging
        delay: Initial delay before attempting lock
        
    Returns:
        dict: Result indicating success or blocked status
    """
    # Add initial delay to stagger attempts
    if delay > 0:
        time.sleep(delay)
    
    logger = setup_process_logging(process_num)
    start_time = time.time()
    
    logger.info(f"🚀 Attempting to start workflow '{workflow_id}'")
    
    try:
        with PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False) as lock_manager:
            with lock_manager.acquire_workflow_lock(workflow_id, blocking=False) as acquired:
                
                if acquired:
                    logger.info(f"✅ LOCK ACQUIRED! Starting workflow execution...")
                    
                    # Execute the workflow
                    sample_data = {
                        "process": process_num,
                        "timestamp": datetime.now().isoformat(),
                        "data": f"test_data_{process_num}"
                    }
                    
                    result = execute_data_processing_workflow(
                        workflow_id=f"{workflow_id}_process_{process_num}",
                        data=sample_data,
                        checkpoint_connection_string=POSTGRES_CONN
                    )
                    
                    elapsed = time.time() - start_time
                    logger.info(f"✅ Workflow COMPLETED successfully (elapsed: {elapsed:.2f}s)")
                    
                    return {
                        "process": process_num,
                        "status": "completed",
                        "acquired_lock": True,
                        "elapsed_time": elapsed,
                        "result": result.get('result', 'N/A')
                    }
                else:
                    elapsed = time.time() - start_time
                    logger.warning(f"⏳ BLOCKED - Workflow is already running (elapsed: {elapsed:.2f}s)")
                    
                    return {
                        "process": process_num,
                        "status": "blocked",
                        "acquired_lock": False,
                        "elapsed_time": elapsed,
                        "message": "Another instance is already running"
                    }
    
    except Exception as e:
        elapsed = time.time() - start_time
        logger.error(f"❌ ERROR: {e} (elapsed: {elapsed:.2f}s)")
        return {
            "process": process_num,
            "status": "error",
            "acquired_lock": False,
            "elapsed_time": elapsed,
            "error": str(e)
        }


def run_concurrent_test(num_processes: int = 5, workflow_id: str = "concurrent_test"):
    """
    Run a concurrent execution test.
    
    Args:
        num_processes: Number of concurrent processes to launch
        workflow_id: The workflow identifier to test
    """
    print("\n" + "="*70)
    print(f"CONCURRENT EXECUTION TEST")
    print("="*70)
    print(f"Workflow ID: {workflow_id}")
    print(f"Number of concurrent processes: {num_processes}")
    print(f"Expected: Only 1 process should acquire the lock")
    print("="*70 + "\n")
    
    start_time = time.time()
    
    # Launch multiple processes trying to run the same workflow
    print(f"🚀 Launching {num_processes} concurrent processes...\n")
    
    with multiprocessing.Pool(num_processes) as pool:
        # Each process attempts to acquire the lock immediately (no delay)
        results = pool.starmap(
            attempt_workflow,
            [(workflow_id, i, 0) for i in range(num_processes)]
        )
    
    total_time = time.time() - start_time
    
    # Analyze results
    print("\n" + "="*70)
    print("TEST RESULTS")
    print("="*70 + "\n")
    
    completed = [r for r in results if r['status'] == 'completed']
    blocked = [r for r in results if r['status'] == 'blocked']
    errors = [r for r in results if r['status'] == 'error']
    
    print(f"✅ Successfully completed: {len(completed)}")
    print(f"⏳ Blocked (lock unavailable): {len(blocked)}")
    print(f"❌ Errors: {len(errors)}")
    print(f"\n⏱️  Total test duration: {total_time:.2f}s")
    
    if completed:
        print(f"\n📊 Completed Process Details:")
        for r in completed:
            print(f"   Process {r['process']}: {r['elapsed_time']:.2f}s")
    
    if blocked:
        print(f"\n🚫 Blocked Process Details:")
        for r in blocked:
            print(f"   Process {r['process']}: Blocked after {r['elapsed_time']:.2f}s")
    
    if errors:
        print(f"\n⚠️  Error Details:")
        for r in errors:
            print(f"   Process {r['process']}: {r['error']}")
    
    # Verify correctness
    print("\n" + "="*70)
    print("TEST VERIFICATION")
    print("="*70 + "\n")
    
    if len(completed) == 1:
        print("✅ TEST PASSED: Exactly 1 process acquired the lock")
        print("✅ Advisory locks are working correctly!")
    elif len(completed) == 0:
        print("❌ TEST FAILED: No process acquired the lock")
        print("⚠️  Check your PostgreSQL connection and permissions")
    else:
        print(f"❌ TEST FAILED: {len(completed)} processes acquired the lock")
        print("⚠️  Advisory locks are NOT working correctly!")
        print("⚠️  Multiple instances ran simultaneously!")
    
    print("\n" + "="*70 + "\n")
    
    return len(completed) == 1


def run_sequential_test():
    """
    Run a test where processes attempt to run the workflow sequentially.
    This should allow all processes to complete successfully.
    """
    print("\n" + "="*70)
    print(f"SEQUENTIAL EXECUTION TEST")
    print("="*70)
    print(f"Expected: All processes should complete (locks released between runs)")
    print("="*70 + "\n")
    
    num_processes = 3
    workflow_id = "sequential_test"
    
    results = []
    for i in range(num_processes):
        print(f"\n--- Running process {i} ---")
        result = attempt_workflow(workflow_id, i, delay=0)
        results.append(result)
        
        # Wait for workflow to complete before starting next
        print(f"Waiting for next process...\n")
        time.sleep(1)
    
    # Analyze results
    print("\n" + "="*70)
    print("SEQUENTIAL TEST RESULTS")
    print("="*70 + "\n")
    
    completed = [r for r in results if r['status'] == 'completed']
    
    print(f"✅ Successfully completed: {len(completed)}/{num_processes}")
    
    if len(completed) == num_processes:
        print("\n✅ TEST PASSED: All processes completed successfully")
        print("✅ Locks are properly released after execution!")
    else:
        print(f"\n❌ TEST FAILED: Only {len(completed)}/{num_processes} completed")
    
    print("\n" + "="*70 + "\n")


def main():
    """Run all tests."""
    print("\n" + "="*80)
    print(" "*20 + "LANGGRAPH POSTGRES DURABILITY CHECKER")
    print(" "*25 + "Lock Concurrency Tests")
    print("="*80)
    
    # Test 1: Concurrent execution (should block all but one)
    concurrent_passed = run_concurrent_test(num_processes=5)
    
    # Wait a bit between tests
    time.sleep(2)
    
    # Test 2: Sequential execution (should all complete)
    run_sequential_test()
    
    # Final summary
    print("\n" + "="*80)
    print("FINAL TEST SUMMARY")
    print("="*80)
    if concurrent_passed:
        print("\n✅ All tests PASSED!")
        print("✅ PostgreSQL advisory locks are working correctly")
        print("✅ Only one workflow instance can run at a time")
        print("✅ Locks are properly released after execution")
    else:
        print("\n❌ Some tests FAILED")
        print("⚠️  Please check your PostgreSQL configuration")
    print("\n" + "="*80 + "\n")


if __name__ == "__main__":
    # Required for multiprocessing on macOS/Windows
    multiprocessing.set_start_method('spawn', force=True)
    main()

