"""
Decorator Usage Example

Demonstrates how to use the @with_workflow_lock decorator to add
lock protection to any function without modifying its code.
"""

import os
import sys
import logging
from dotenv import load_dotenv

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from framework import PostgresLockManager, with_workflow_lock
from framework.workflow_executor import WorkflowAlreadyRunningError
from workflows.data_processing_workflow import execute_data_processing_workflow

# Load environment variables
load_dotenv()

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# PostgreSQL connection string
POSTGRES_CONN = os.getenv(
    "POSTGRES_CONNECTION",
    "postgresql://user:password@localhost:5432/langgraph_db"
)

# Create global lock manager
lock_manager = PostgresLockManager(POSTGRES_CONN)


# Example 1: Simple function with default workflow_id (uses function name)
@with_workflow_lock(lock_manager)
def simple_task():
    """A simple task that will be protected by a lock."""
    logger.info("Executing simple task...")
    import time
    time.sleep(3)
    return {"status": "completed", "task": "simple_task"}


# Example 2: Function with custom workflow_id (type-safe mode)
@with_workflow_lock(lock_manager, workflow_id="custom_report_generator", on_locked="raise")
def generate_report(report_type: str, date: str) -> dict:
    """Generate a report with lock protection. Type-safe - always returns dict."""
    logger.info(f"Generating {report_type} report for {date}...")
    import time
    time.sleep(3)
    return {
        "report_type": report_type,
        "date": date,
        "status": "generated"
    }


# Example 3: Critical process with exception on lock failure
@with_workflow_lock(lock_manager, workflow_id="critical_process", on_locked="raise")
def critical_process(data: dict) -> dict:
    """A critical process that must not run concurrently."""
    logger.info("Executing critical process...")
    import time
    time.sleep(3)
    return {"status": "completed", "data_processed": len(data)}


# Example 4: Workflow function with decorator
@with_workflow_lock(lock_manager, workflow_id="decorated_workflow")
def run_data_workflow(data: dict):
    """Run the LangGraph workflow with decorator-based locking."""
    logger.info("Running decorated workflow...")
    return execute_data_processing_workflow(
        workflow_id="decorated_workflow_inner",
        data=data,
        checkpoint_connection_string=POSTGRES_CONN
    )


def main():
    """Demonstrate decorator usage."""
    print("\n" + "="*70)
    print("Decorator Usage Example - Pluggable Lock Decorators")
    print("="*70 + "\n")
    
    try:
        # Example 1: Simple task
        print("1️⃣  Running simple task...")
        result1 = simple_task()
        print(f"   Result: {result1}\n")
        
        # Example 2: Custom workflow_id (with exception handling)
        print("2️⃣  Generating custom report...")
        try:
            result2 = generate_report("sales", "2024-01-01")
            print(f"   Result: {result2}\n")
        except WorkflowAlreadyRunningError as e:
            print(f"   Locked: {e}\n")
        
        # Example 3: Critical process (with exception handling)
        print("3️⃣  Running critical process...")
        try:
            result3 = critical_process({"key": "value", "items": [1, 2, 3]})
            print(f"   Result: {result3}\n")
        except WorkflowAlreadyRunningError as e:
            print(f"   Locked: {e}\n")
        
        # Example 4: Decorated workflow
        print("4️⃣  Running decorated LangGraph workflow...")
        result4 = run_data_workflow({
            "product": "Widget",
            "quantity": 100,
            "price": 29.99
        })
        print(f"   Workflow completed!")
        print(f"   Messages: {result4.get('messages', [])}\n")
        
    except Exception as e:
        print(f"\n❌ Error: {e}\n")
    finally:
        # Cleanup
        lock_manager.close()
    
    print("="*70 + "\n")


if __name__ == "__main__":
    main()

