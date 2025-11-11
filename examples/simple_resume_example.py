#!/usr/bin/env python3
"""
Simple Resume Example

Shows how easy it is to resume a workflow from a checkpoint.
Just one function call - that's it!
"""

import os
import sys
import logging
from dotenv import load_dotenv

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from framework import resume_workflow
from workflows.data_processing_workflow import execute_data_processing_workflow

# Load environment
load_dotenv()

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configuration
POSTGRES_CONN = os.getenv(
    "POSTGRES_CONNECTION",
    "postgresql://user:password@localhost:5432/langgraph_db"
)


def main():
    """Demonstrate simple workflow resume."""
    print("\n" + "=" * 70)
    print("Simple Workflow Resume Example")
    print("=" * 70 + "\n")
    
    # ======================================================================
    # Example: Resume a Workflow
    # ======================================================================
    
    print("To test this:")
    print("1. Start a workflow: python examples/basic_usage.py")
    print("2. Kill it mid-execution (Ctrl+C)")
    print("3. Note the workflow_id from the output")
    print("4. Run this script with that workflow_id\n")
    
    # Get workflow_id from user or use example
    workflow_id = input("Enter workflow_id to resume (or press Enter for demo): ").strip()
    
    if not workflow_id:
        print("\nDemo mode: Checking for any incomplete workflows...")
        
        # Find an incomplete workflow
        import psycopg2
        try:
            conn = psycopg2.connect(POSTGRES_CONN)
            cursor = conn.cursor()
            cursor.execute("""
                SELECT thread_id, checkpoint_id, updated_at
                FROM checkpoints
                WHERE checkpoint_id NOT LIKE '%END%'
                ORDER BY updated_at DESC
                LIMIT 1
            """)
            result = cursor.fetchone()
            cursor.close()
            conn.close()
            
            if result:
                workflow_id = result[0]
                print(f"\nFound incomplete workflow: {workflow_id}")
                print(f"Last checkpoint: {result[1]}")
                print(f"Last updated: {result[2]}\n")
            else:
                print("\n❌ No incomplete workflows found!")
                print("Start a workflow and kill it mid-execution to test resume.\n")
                return
        except Exception as e:
            print(f"\n❌ Error finding workflows: {e}")
            print("Make sure PostgreSQL is running and configured correctly.\n")
            return
    
    # ======================================================================
    # The Magic Line - Resume in One Function Call!
    # ======================================================================
    
    print(f"Resuming workflow: {workflow_id}...\n")
    
    print("Option 1: Simple - Framework handles everything")
    print("-" * 70)
    print("result = resume_workflow(")
    print(f"    workflow_id='{workflow_id}',")
    print("    postgres_conn=POSTGRES_CONN")
    print(")\n")
    
    print("Option 2: With custom executor (for your specific workflow)")
    print("-" * 70)
    
    # Define custom executor for data processing workflow
    def data_processing_executor(wf_id: str):
        """Custom executor for data processing workflow."""
        return execute_data_processing_workflow(
            workflow_id="data_processing",
            data=None,
            checkpoint_connection_string=POSTGRES_CONN,
            thread_id=wf_id,
            resume=True
        )
    
    # THIS IS ALL YOU NEED! Just pass workflow_id and optionally executor
    result = resume_workflow(
        workflow_id=workflow_id,
        postgres_conn=POSTGRES_CONN,
        workflow_executor=data_processing_executor  # Optional: for custom workflows
    )
    
    # ======================================================================
    # Check the Result
    # ======================================================================
    
    print("\n" + "=" * 70)
    print("Resume Result")
    print("=" * 70 + "\n")
    
    if result['status'] == 'success':
        print("✅ SUCCESS!")
        print(f"   Workflow {workflow_id} resumed successfully")
        print(f"   Result: {result.get('result', {}).get('result', 'N/A')}")
        
    elif result['status'] == 'already_running':
        print("⏳ ALREADY RUNNING")
        print(f"   Another process is already resuming {workflow_id}")
        print("   This is expected if you run multiple instances!")
        
    elif result['status'] == 'not_found':
        print("❌ NOT FOUND")
        print(f"   No checkpoint found for workflow {workflow_id}")
        print("   Make sure the workflow_id is correct")
        
    else:
        print("❌ ERROR")
        print(f"   {result.get('error', 'Unknown error')}")
    
    print("\n" + "=" * 70 + "\n")
    
    # ======================================================================
    # That's It!
    # ======================================================================
    
    print("Key Points:")
    print("  • Framework handles resume logic (no need to write it!)")
    print("  • Just pass workflow_id + postgres_conn")
    print("  • Optionally provide custom executor for your workflow")
    print("  • Lock protection: Automatic (uses @with_workflow_lock internally)")
    print("  • Multi-instance safe: Yes")
    print("\nSimple, clean, works!")


if __name__ == "__main__":
    main()

