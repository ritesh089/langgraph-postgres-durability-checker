"""
Mixin Usage Example

Demonstrates how to use the LockableWorkflowMixin to add locking
capabilities to workflow classes.
"""

import os
import sys
import logging
from dotenv import load_dotenv

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from framework import PostgresLockManager, LockableWorkflowMixin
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


class DataPipelineWorkflow(LockableWorkflowMixin):
    """
    Example workflow class using the LockableWorkflowMixin.
    
    This class inherits locking capabilities without tight coupling.
    """
    
    def __init__(self, lock_manager: PostgresLockManager, pipeline_name: str):
        """Initialize the pipeline with locking."""
        self.pipeline_name = pipeline_name
        # Setup locking with default workflow_id
        self.setup_locking(lock_manager, default_workflow_id=pipeline_name)
        logger.info(f"Initialized pipeline: {pipeline_name}")
    
    def run(self, data: dict) -> dict:
        """
        Run the pipeline with automatic lock protection.
        """
        # Use the mixin's acquire_lock method
        with self.acquire_lock() as acquired:
            if acquired:
                logger.info(f"Pipeline '{self.pipeline_name}' started")
                
                # Execute the actual workflow
                result = execute_data_processing_workflow(
                    workflow_id=self.pipeline_name,
                    data=data,
                    checkpoint_connection_string=POSTGRES_CONN
                )
                
                logger.info(f"Pipeline '{self.pipeline_name}' completed")
                return result
            else:
                logger.warning(f"Pipeline '{self.pipeline_name}' is already running")
                return {
                    "status": "already_running",
                    "message": "Another instance is running"
                }
    
    def check_status(self) -> dict:
        """Check if this pipeline is currently locked."""
        is_locked = self.is_workflow_locked()
        return {
            "pipeline": self.pipeline_name,
            "is_running": is_locked,
            "status": "locked" if is_locked else "available"
        }


class ReportGenerator(LockableWorkflowMixin):
    """
    Another example class using the mixin pattern.
    """
    
    def __init__(self, lock_manager: PostgresLockManager):
        self.setup_locking(lock_manager, default_workflow_id="report_generator")
    
    def generate_daily_report(self, date: str) -> dict:
        """Generate daily report with lock protection."""
        with self.acquire_lock(workflow_id=f"daily_report_{date}") as acquired:
            if acquired:
                logger.info(f"Generating daily report for {date}")
                import time
                time.sleep(2)
                return {
                    "report_date": date,
                    "status": "generated",
                    "records": 1234
                }
            else:
                return {
                    "status": "already_running",
                    "report_date": date
                }


def main():
    """Demonstrate mixin usage."""
    print("\n" + "="*70)
    print("Mixin Usage Example - LockableWorkflowMixin")
    print("="*70 + "\n")
    
    # Create lock manager
    with PostgresLockManager(POSTGRES_CONN) as lock_manager:
        
        # Example 1: DataPipelineWorkflow
        print("1️⃣  Creating and running DataPipelineWorkflow...")
        pipeline = DataPipelineWorkflow(lock_manager, "customer_data_pipeline")
        
        # Check status before running
        status = pipeline.check_status()
        print(f"   Pipeline status: {status['status']}\n")
        
        # Run the pipeline
        sample_data = {
            "customer_id": "C001",
            "name": "Alice Smith",
            "email": "alice@example.com"
        }
        
        result = pipeline.run(sample_data)
        print(f"   Pipeline result: {result.get('result', result.get('status'))}\n")
        
        # Check status after running
        status_after = pipeline.check_status()
        print(f"   Pipeline status after: {status_after['status']}\n")
        
        # Example 2: ReportGenerator
        print("2️⃣  Creating and using ReportGenerator...")
        report_gen = ReportGenerator(lock_manager)
        
        report = report_gen.generate_daily_report("2024-01-15")
        print(f"   Report generated: {report}\n")
        
    print("="*70 + "\n")


if __name__ == "__main__":
    main()

