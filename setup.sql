-- Setup script for LangGraph PostgreSQL durability checker

-- Create database (run this as postgres superuser)
-- Uncomment if you need to create the database:
-- CREATE DATABASE langgraph_db;

-- Connect to the database
\c langgraph_db;

-- Create checkpoints table for LangGraph
-- This table stores workflow state snapshots
CREATE TABLE IF NOT EXISTS checkpoints (
    thread_id TEXT NOT NULL,
    checkpoint_id TEXT NOT NULL,
    parent_checkpoint_id TEXT,
    checkpoint JSONB NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (thread_id, checkpoint_id)
);

-- Create indexes for better query performance
CREATE INDEX IF NOT EXISTS idx_checkpoints_thread_id 
    ON checkpoints(thread_id);

CREATE INDEX IF NOT EXISTS idx_checkpoints_created_at 
    ON checkpoints(created_at);

CREATE INDEX IF NOT EXISTS idx_checkpoints_parent 
    ON checkpoints(parent_checkpoint_id);

-- Create a table to track workflow executions (optional, for monitoring)
CREATE TABLE IF NOT EXISTS workflow_executions (
    id SERIAL PRIMARY KEY,
    workflow_id TEXT NOT NULL,
    thread_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed', 'interrupted')),
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP,
    error_message TEXT,
    metadata JSONB DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_workflow_executions_workflow_id 
    ON workflow_executions(workflow_id);

CREATE INDEX IF NOT EXISTS idx_workflow_executions_status 
    ON workflow_executions(status);

-- Grant permissions (adjust username as needed)
-- GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO your_username;
-- GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO your_username;

-- Verify tables were created
SELECT tablename FROM pg_tables WHERE schemaname = 'public';

