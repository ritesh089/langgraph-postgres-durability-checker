"""
Basic Usage Example

Demonstrates the simplest way to use the locking framework with a LangGraph workflow.
"""

import os
import sys
import logging
from dotenv import load_dotenv

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from framework import PostgresLockManager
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


def main():
    """
    Basic example: Run a workflow with lock protection.
    """
    print("\n" + "="*70)
    print("Basic Usage Example - LangGraph with PostgreSQL Advisory Locks")
    print("="*70 + "\n")
    
    # Sample data to process
    sample_data = {
        "customer_id": "12345",
        "name": "John Doe",
        "email": "john@example.com",
        "order_total": 99.99,
        "items": 3
    }
    
    workflow_id = "data_processing_basic_example"
    
    # Create lock manager
    with PostgresLockManager(POSTGRES_CONN) as lock_manager:
        print(f"🔒 Lock manager initialized\n")
        
        # Acquire lock and run workflow
        print(f"Attempting to acquire lock for workflow: {workflow_id}\n")
        
        with lock_manager.acquire_workflow_lock(workflow_id, blocking=False) as acquired:
            if acquired:
                print(f"✅ Lock acquired! Starting workflow execution...\n")
                
                try:
                    # Execute the workflow
                    result = execute_data_processing_workflow(
                        workflow_id=workflow_id,
                        data=sample_data,
                        checkpoint_connection_string=POSTGRES_CONN,
                        thread_id=f"{workflow_id}_thread_001"
                    )
                    
                    print("\n" + "="*70)
                    print("WORKFLOW COMPLETED SUCCESSFULLY")
                    print("="*70)
                    print(f"\nFinal Result:\n{result.get('result', 'N/A')}")
                    print(f"\nProcessing Log:")
                    for msg in result.get('messages', []):
                        print(f"  {msg}")
                    print(f"\nTotal Steps: {result.get('step_count', 0)}")
                    
                except Exception as e:
                    print(f"\n❌ Workflow failed: {e}")
                    
            else:
                print(f"⏳ Could not acquire lock - workflow is already running")
                print(f"Another instance of '{workflow_id}' is currently executing")
    
    print("\n🔓 Lock released and connection pool closed")
    print("\n" + "="*70 + "\n")


if __name__ == "__main__":
    main()

