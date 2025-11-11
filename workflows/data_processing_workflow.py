"""
Sample Data Processing Workflow with LangGraph and PostgreSQL Checkpointing

This workflow demonstrates:
1. Durable execution with checkpoints
2. State persistence at each step
3. Ability to resume from any point
4. Integration with PostgreSQL backend
"""

from typing import TypedDict, Annotated, List
from operator import add
import time
import logging
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.postgres import PostgresSaver

logger = logging.getLogger(__name__)


class DataProcessingState(TypedDict):
    """
    State for the data processing workflow.
    
    The Annotated[int, add] means that when this field is updated,
    the new value is ADDED to the old value instead of replacing it.
    """
    step_count: Annotated[int, add]  # Accumulates steps
    messages: List[str]  # Log of operations
    data: dict  # The data being processed
    result: str  # Final result
    error: str  # Any error that occurred


def validate_data(state: DataProcessingState) -> DataProcessingState:
    """
    Step 1: Validate incoming data.
    
    This simulates a validation step that takes some time.
    The state is checkpointed after this step completes.
    """
    logger.info(f"[STEP 1] Validating data... Current steps: {state.get('step_count', 0)}")
    
    # Simulate some work
    time.sleep(2)
    
    data = state.get('data', {})
    messages = state.get('messages', [])
    
    # Perform validation
    if not data:
        messages.append("⚠️  Step 1: Validation failed - no data provided")
        return {
            "step_count": 1,
            "messages": messages,
            "error": "No data provided"
        }
    
    messages.append(f"✓ Step 1: Data validated - {len(data)} fields found")
    logger.info(f"[STEP 1] Validation completed successfully")
    
    return {
        "step_count": 1,
        "messages": messages,
    }


def transform_data(state: DataProcessingState) -> DataProcessingState:
    """
    Step 2: Transform the data.
    
    This simulates a data transformation step.
    State is checkpointed after completion.
    """
    logger.info(f"[STEP 2] Transforming data... Current steps: {state.get('step_count', 0)}")
    
    # Simulate some work
    time.sleep(2)
    
    data = state.get('data', {})
    messages = state.get('messages', [])
    
    # Transform data (example: convert to uppercase)
    transformed_data = {
        k: str(v).upper() if isinstance(v, str) else v 
        for k, v in data.items()
    }
    
    messages.append(f"✓ Step 2: Data transformed - {len(transformed_data)} fields processed")
    logger.info(f"[STEP 2] Transformation completed successfully")
    
    return {
        "step_count": 1,
        "messages": messages,
        "data": transformed_data
    }


def enrich_data(state: DataProcessingState) -> DataProcessingState:
    """
    Step 3: Enrich the data with additional information.
    
    This simulates a data enrichment step (e.g., calling external APIs).
    State is checkpointed after completion.
    """
    logger.info(f"[STEP 3] Enriching data... Current steps: {state.get('step_count', 0)}")
    
    # Simulate some work (e.g., API calls)
    time.sleep(2)
    
    data = state.get('data', {})
    messages = state.get('messages', [])
    
    # Enrich data (example: add metadata)
    enriched_data = {
        **data,
        "_enriched": True,
        "_timestamp": time.time(),
        "_record_count": len(data)
    }
    
    messages.append(f"✓ Step 3: Data enriched - added {len(enriched_data) - len(data)} metadata fields")
    logger.info(f"[STEP 3] Enrichment completed successfully")
    
    return {
        "step_count": 1,
        "messages": messages,
        "data": enriched_data
    }


def save_results(state: DataProcessingState) -> DataProcessingState:
    """
    Step 4: Save the processed data and generate final result.
    
    This is the final step that produces the workflow output.
    """
    logger.info(f"[STEP 4] Saving results... Current steps: {state.get('step_count', 0)}")
    
    # Simulate saving to database/storage
    time.sleep(2)
    
    data = state.get('data', {})
    messages = state.get('messages', [])
    total_steps = state.get('step_count', 0)
    
    # Generate result summary
    result = (
        f"Data processing completed successfully!\n"
        f"Total steps: {total_steps}\n"
        f"Fields processed: {len(data)}\n"
        f"Enriched: {data.get('_enriched', False)}"
    )
    
    messages.append("✓ Step 4: Results saved successfully")
    logger.info(f"[STEP 4] Save completed successfully")
    
    return {
        "step_count": 1,
        "messages": messages,
        "result": result
    }


def create_data_processing_workflow(checkpoint_connection_string: str) -> StateGraph:
    """
    Create the data processing workflow with PostgreSQL checkpointing.
    
    Args:
        checkpoint_connection_string: PostgreSQL connection string for checkpoints
        
    Returns:
        Compiled StateGraph with checkpointing enabled
        
    Example:
        >>> workflow = create_data_processing_workflow(conn_string)
        >>> result = workflow.invoke(initial_state, config)
    """
    # Create PostgreSQL checkpointer
    checkpointer = PostgresSaver.from_conn_string(checkpoint_connection_string)
    
    # Define the graph
    workflow = StateGraph(DataProcessingState)
    
    # Add nodes for each step
    workflow.add_node("validate", validate_data)
    workflow.add_node("transform", transform_data)
    workflow.add_node("enrich", enrich_data)
    workflow.add_node("save", save_results)
    
    # Define the flow
    workflow.set_entry_point("validate")
    workflow.add_edge("validate", "transform")
    workflow.add_edge("transform", "enrich")
    workflow.add_edge("enrich", "save")
    workflow.add_edge("save", END)
    
    # Compile with checkpointing enabled
    compiled_workflow = workflow.compile(checkpointer=checkpointer)
    
    logger.info("Data processing workflow created with PostgreSQL checkpointing")
    return compiled_workflow


def execute_data_processing_workflow(
    workflow_id: str,
    data: dict,
    checkpoint_connection_string: str,
    thread_id: str = None,
    resume: bool = False
) -> dict:
    """
    Execute the data processing workflow.
    
    Args:
        workflow_id: Unique identifier for this workflow instance
        data: The data to process
        checkpoint_connection_string: PostgreSQL connection for checkpoints
        thread_id: Thread ID for this execution (for checkpointing/resuming)
        resume: If True, resume from last checkpoint
        
    Returns:
        Final workflow state
        
    Example:
        >>> result = execute_data_processing_workflow(
        ...     workflow_id="daily_processing",
        ...     data={"name": "john", "age": 30},
        ...     checkpoint_connection_string=conn_string,
        ...     thread_id="run_001"
        ... )
    """
    import uuid
    
    # Generate thread_id if not provided
    if not thread_id:
        thread_id = f"{workflow_id}_{uuid.uuid4().hex[:8]}"
    
    logger.info(f"Starting workflow execution: {workflow_id} (thread: {thread_id})")
    
    # Create the workflow
    app = create_data_processing_workflow(checkpoint_connection_string)
    
    # Configure execution with thread_id for checkpointing
    config = {
        "configurable": {
            "thread_id": thread_id
        }
    }
    
    try:
        if resume:
            logger.info(f"Resuming workflow from checkpoint for thread: {thread_id}")
            # Resume from checkpoint - invoke with None to continue from last state
            result = app.invoke(None, config)
        else:
            # Start fresh with initial state
            initial_state = {
                "step_count": 0,
                "messages": [],
                "data": data,
                "result": "",
                "error": ""
            }
            result = app.invoke(initial_state, config)
        
        logger.info(f"Workflow completed: {workflow_id}")
        logger.info(f"Final result: {result.get('result', 'N/A')}")
        
        return result
        
    except Exception as e:
        logger.error(f"Workflow failed: {workflow_id} - {e}", exc_info=True)
        raise

