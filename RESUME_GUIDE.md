# Workflow Resume Guide

**Version:** 0.9.0  
**Date:** 2025-11-11

Complete guide to using the safe resume and auto-resume features for LangGraph workflows.

---

## 📋 Table of Contents

1. [Overview](#overview)
2. [Safe Manual Resume](#safe-manual-resume)
3. [Auto-Resume Configuration](#auto-resume-configuration)
4. [Production Patterns](#production-patterns)
5. [API Reference](#api-reference)
6. [Troubleshooting](#troubleshooting)

---

## Overview

### What is Workflow Resume?

When a LangGraph workflow fails mid-execution, its state is saved as a checkpoint in PostgreSQL. The resume feature allows you to:

1. **Detect** failed workflows automatically
2. **Resume** from the last checkpoint safely
3. **Prevent** duplicate processing across instances

### Two Ways to Resume

| Feature | Use Case | Trigger | Setup |
|---------|----------|---------|-------|
| **Manual Resume** | On-demand recovery | Manual command | Simple |
| **Auto-Resume** | Automatic recovery | Background monitor | Requires config |

---

## Safe Manual Resume

### 🔐 Lock Protection: How It Works

The framework **automatically protects** all resume operations with the `@with_workflow_lock` decorator. You don't need to add it yourself!

**Internally, the framework does this:**

```python
# Inside WorkflowResumeManager.resume_workflow()
@with_workflow_lock(
    self.lock_manager,
    workflow_id=f"resume_{thread_id}",
    blocking=False,
    on_locked="raise"
)
def _do_resume():
    return resume_function(thread_id)  # Your function is called here
```

**This ensures:**
- ✅ Only ONE instance can resume each workflow
- ✅ Multi-instance deployments are safe
- ✅ No duplicate processing
- ✅ No race conditions

**You just write:**

```python
def my_resume_func(thread_id: str):
    return execute_workflow(thread_id=thread_id, resume=True)
```

That's it! The framework wraps your function with lock protection automatically.

---

### Quick Start

```python
from framework import (
    PostgresLockManager,
    WorkflowResumeManager
)

# 1. Create managers
lock_mgr = PostgresLockManager(POSTGRES_CONN)
resume_mgr = WorkflowResumeManager(
    postgres_conn=POSTGRES_CONN,
    lock_manager=lock_mgr
)

# 2. Find failed workflows
failed = resume_mgr.find_failed_workflows()

# 3. Resume one
def my_resume_func(thread_id: str):
    return execute_workflow(thread_id=thread_id, resume=True)

result = resume_mgr.resume_workflow(
    thread_id=failed[0].thread_id,
    resume_function=my_resume_func
)
```

### Finding Failed Workflows

```python
# Find workflows that appear to have failed
failed = resume_mgr.find_failed_workflows(
    min_age_minutes=5,   # Not updated in 5+ minutes (likely crashed)
    max_age_hours=24     # Created in last 24 hours (not ancient)
)

for checkpoint in failed:
    print(f"Thread ID: {checkpoint.thread_id}")
    print(f"Last Checkpoint: {checkpoint.checkpoint_id}")
    print(f"Updated: {checkpoint.updated_at}")
```

### Resuming a Workflow

**Important:** Lock protection is handled **automatically** by the framework! You don't need to add the `@with_workflow_lock` decorator yourself. The `WorkflowResumeManager` internally uses it to ensure only one instance can resume each workflow.

```python
# Define how to resume your specific workflow
def my_resume_function(thread_id: str):
    """
    This function is called to resume the workflow.
    Customize it for your workflow implementation.
    """
    return execute_data_processing_workflow(
        workflow_id="data_processing",
        data=None,  # Not needed for resume
        checkpoint_connection_string=POSTGRES_CONN,
        thread_id=thread_id,  # SAME thread_id as failed execution
        resume=True  # KEY: Tell LangGraph to resume
    )

# Resume with lock protection (only ONE instance can resume)
result = resume_mgr.resume_workflow(
    thread_id="workflow_abc123",
    resume_function=my_resume_function,
    blocking=False  # Don't wait if another instance is resuming
)

# Check result
if result['status'] == 'success':
    print("✅ Resume successful!")
elif result['status'] == 'already_running':
    print("⏳ Another instance is already resuming")
else:
    print(f"❌ Error: {result['error']}")
```

### Resuming All Failed Workflows

```python
# Resume all failed workflows at once
summary = resume_mgr.resume_all_failed(
    resume_function=my_resume_function,
    min_age_minutes=5,
    max_age_hours=24
)

print(f"Total: {summary['total']}")
print(f"Successful: {summary['success']}")
print(f"Already running: {summary['already_running']}")
print(f"Errors: {summary['errors']}")
```

### Verifying Completion

```python
# Check if workflow completed after resume
is_complete = resume_mgr.verify_completion("workflow_abc123")

if is_complete:
    print("✅ Workflow completed successfully!")
else:
    print("⚠️ Workflow still incomplete")
```

---

## Auto-Resume Configuration

### Quick Start

```python
from framework import (
    WorkflowAutoResume,
    AutoResumeConfig,
    create_lock_manager_with_retry
)

# 1. Create lock manager
lock_mgr = create_lock_manager_with_retry(POSTGRES_CONN)

# 2. Define resume function
def my_resume_func(thread_id: str):
    return execute_workflow(thread_id=thread_id, resume=True)

# 3. Start auto-resume
auto_resume = WorkflowAutoResume(
    postgres_conn=POSTGRES_CONN,
    lock_manager=lock_mgr,
    resume_function=my_resume_func
)

auto_resume.start()  # Runs in background thread!

# That's it! Auto-resume is now monitoring and recovering failed workflows
```

### Configuration Options

```python
# Custom configuration
config = AutoResumeConfig(
    # Detection settings
    check_interval=60,        # Check every 60 seconds
    min_age_minutes=5,        # Consider failed after 5 minutes
    max_age_hours=24,         # Look back 24 hours
    
    # Retry settings
    max_retries=3,            # Try up to 3 times per workflow
    backoff_seconds=60,       # Exponential backoff: 60s, 120s, 240s
    
    # Cleanup settings
    cleanup_old_checkpoints=True,  # Auto-cleanup enabled
    cleanup_days=7,           # Keep checkpoints for 7 days
    cleanup_interval_hours=24  # Cleanup once per day
)

auto_resume = WorkflowAutoResume(
    postgres_conn=POSTGRES_CONN,
    lock_manager=lock_mgr,
    resume_function=my_resume_func,
    config=config  # Use custom config
)
```

### Monitoring Auto-Resume

```python
# Get current status
status = auto_resume.get_status()

print(f"Running: {status['running']}")
print(f"Tracked workflows: {status['tracked_workflows']}")
print(f"Total detections: {status['statistics']['total_detections']}")
print(f"Successful resumes: {status['statistics']['successful_resumes']}")
print(f"Failed resumes: {status['statistics']['failed_resumes']}")

# List currently tracked workflows
for wf in status['workflows']:
    print(f"  {wf['thread_id']}: {wf['retry_count']}/{wf['max_retries']} retries")
```

### Stopping Auto-Resume

```python
# Gracefully stop monitoring
auto_resume.stop()

# Or use context manager (automatic cleanup)
with WorkflowAutoResume(...) as auto:
    # Auto-resume runs while in context
    pass
# Automatically stopped here
```

---

## Production Patterns

### Pattern 1: Basic Production Setup

```python
# production_app.py

from framework import (
    create_lock_manager_with_retry,
    WorkflowAutoResume,
    AutoResumeConfig
)
import logging
import atexit
import signal

logger = logging.getLogger(__name__)

# Configuration
POSTGRES_CONN = "postgresql://..."

# Create lock manager with retry (handles PostgreSQL not ready)
lock_mgr = create_lock_manager_with_retry(
    POSTGRES_CONN,
    max_attempts=10,
    delay=3.0
)

# Define resume function for your workflow
def resume_my_workflow(thread_id: str):
    logger.info(f"Auto-resuming workflow: {thread_id}")
    return execute_data_processing_workflow(
        thread_id=thread_id,
        resume=True
    )

# Create auto-resume with production config
config = AutoResumeConfig(
    check_interval=60,
    max_retries=5,
    cleanup_old_checkpoints=True
)

auto_resume = WorkflowAutoResume(
    postgres_conn=POSTGRES_CONN,
    lock_manager=lock_mgr,
    resume_function=resume_my_workflow,
    config=config
)

# Start auto-resume
auto_resume.start()
logger.info("✅ Auto-resume enabled")

# Register cleanup handlers
def cleanup():
    logger.info("Shutting down...")
    auto_resume.stop()
    lock_mgr.close()

atexit.register(cleanup)
signal.signal(signal.SIGTERM, lambda s, f: cleanup())

# Your application code here...
# Auto-resume runs in background automatically!
```

### Pattern 2: Kubernetes/Docker Deployment

```python
# Dockerfile
FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Run with auto-resume enabled
CMD ["python", "production_app.py"]
```

```yaml
# kubernetes-deployment.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: workflow-processor
spec:
  replicas: 3  # Multiple instances
  template:
    spec:
      containers:
      - name: app
        image: myapp:latest
        env:
        - name: POSTGRES_CONN
          valueFrom:
            secretKeyRef:
              name: db-secret
              key: connection-string
        # Auto-resume runs on all replicas
        # Advisory locks ensure only ONE resumes each workflow
```

### Pattern 3: Environment-Specific Config

```python
# config.py

from framework import AutoResumeConfig
import os

ENV = os.getenv("ENVIRONMENT", "development")

RESUME_CONFIGS = {
    "development": AutoResumeConfig(
        check_interval=30,  # Check frequently
        max_retries=3,
        cleanup_old_checkpoints=False  # Keep all for debugging
    ),
    
    "staging": AutoResumeConfig(
        check_interval=60,
        max_retries=5,
        cleanup_old_checkpoints=True,
        cleanup_days=7
    ),
    
    "production": AutoResumeConfig(
        check_interval=60,
        max_retries=5,
        backoff_seconds=120,  # Longer backoff
        cleanup_old_checkpoints=True,
        cleanup_days=30  # Keep longer in prod
    )
}

# Get config for current environment
config = RESUME_CONFIGS.get(ENV, RESUME_CONFIGS["development"])
```

### Pattern 4: Health Check Integration

```python
# Flask health check endpoint
from flask import Flask, jsonify

app = Flask(__name__)

@app.route("/health", methods=["GET"])
def health_check():
    """Health check endpoint for Kubernetes."""
    
    # Check auto-resume status
    auto_resume_status = auto_resume.get_status()
    
    # Check lock manager
    lock_mgr_health = lock_mgr.health_check()
    
    is_healthy = (
        auto_resume_status['running'] and
        lock_mgr_health['healthy']
    )
    
    return jsonify({
        "status": "healthy" if is_healthy else "unhealthy",
        "auto_resume": {
            "running": auto_resume_status['running'],
            "tracked_workflows": auto_resume_status['tracked_workflows'],
            "successful_resumes": auto_resume_status['statistics']['successful_resumes']
        },
        "lock_manager": lock_mgr_health
    }), 200 if is_healthy else 503
```

---

## API Reference

### WorkflowResumeManager

```python
class WorkflowResumeManager:
    def __init__(
        self,
        postgres_conn: str,
        lock_manager: PostgresLockManager,
        checkpoint_table: str = "checkpoints"
    )
    
    def find_failed_workflows(
        self,
        min_age_minutes: int = 5,
        max_age_hours: int = 24
    ) -> List[WorkflowCheckpoint]
    
    def resume_workflow(
        self,
        thread_id: str,
        resume_function: Callable[[str], Any],
        blocking: bool = False,
        timeout_seconds: Optional[int] = None
    ) -> Dict[str, Any]
    
    def resume_all_failed(
        self,
        resume_function: Callable[[str], Any],
        min_age_minutes: int = 5,
        max_age_hours: int = 24
    ) -> Dict[str, Any]
    
    def verify_completion(self, thread_id: str) -> bool
    
    def get_checkpoint_status(self, thread_id: str) -> Optional[WorkflowCheckpoint]
```

### WorkflowAutoResume

```python
class WorkflowAutoResume:
    def __init__(
        self,
        postgres_conn: str,
        lock_manager: PostgresLockManager,
        resume_function: Callable[[str], Any],
        config: Optional[AutoResumeConfig] = None
    )
    
    def start() -> None
    def stop() -> None
    def get_status() -> Dict[str, Any]
    def pause() -> None
    def resume() -> None
```

### AutoResumeConfig

```python
@dataclass
class AutoResumeConfig:
    check_interval: int = 60
    min_age_minutes: int = 5
    max_age_hours: int = 24
    max_retries: int = 3
    backoff_seconds: int = 60
    cleanup_old_checkpoints: bool = False
    cleanup_days: int = 7
    cleanup_interval_hours: int = 24
```

---

## Troubleshooting

### Problem: Workflows Not Being Detected

**Symptoms:** `find_failed_workflows()` returns empty list

**Solutions:**
1. Check `min_age_minutes` - workflow might not be old enough
2. Check `max_age_hours` - workflow might be too old
3. Verify checkpoint table name matches your setup
4. Check PostgreSQL connection

```python
# Debug: Check checkpoint table directly
import psycopg2
conn = psycopg2.connect(POSTGRES_CONN)
cursor = conn.cursor()
cursor.execute("SELECT COUNT(*) FROM checkpoints")
print(f"Total checkpoints: {cursor.fetchone()[0]}")
```

### Problem: Resume Keeps Failing

**Symptoms:** Workflows detected but resume fails repeatedly

**Solutions:**
1. Check `resume_function` implementation
2. Verify `thread_id` is correct
3. Check for errors in logs
4. Verify workflow can actually resume from that checkpoint

```python
# Debug: Try manual resume
result = resume_mgr.resume_workflow(
    thread_id="problem_workflow",
    resume_function=my_resume_func
)
print(f"Status: {result['status']}")
print(f"Error: {result.get('error')}")
```

### Problem: Multiple Instances Resuming Same Workflow

**Symptoms:** Duplicate processing, "already_running" errors

**Solutions:**
1. Verify all instances use SAME `lock_manager`
2. Check all instances connect to SAME PostgreSQL
3. Ensure advisory locks are enabled in PostgreSQL

```python
# Verify lock protection is working
result = resume_mgr.resume_workflow(...)
if result['status'] == 'already_running':
    print("✅ Lock protection working correctly!")
```

### Problem: Auto-Resume Not Running

**Symptoms:** `get_status()` shows `running: False`

**Solutions:**
1. Check if `start()` was called
2. Check for exceptions in logs
3. Verify background thread is running

```python
# Check status
status = auto_resume.get_status()
print(f"Running: {status['running']}")

# Restart if needed
if not status['running']:
    auto_resume.start()
```

---

## Best Practices

### ✅ Do's

1. **Use lock protection** - Always use `WorkflowResumeManager` or `WorkflowAutoResume`
2. **Configure for your environment** - Tune `AutoResumeConfig` settings
3. **Monitor statistics** - Regularly check `get_status()`
4. **Test resume function** - Verify your resume function works correctly
5. **Enable cleanup** - Set `cleanup_old_checkpoints=True` in production

### ❌ Don'ts

1. **Don't bypass lock protection** - Always use the managers
2. **Don't set check_interval too low** - Avoid hammering database
3. **Don't set max_retries too high** - Failed workflows should eventually give up
4. **Don't ignore errors** - Monitor failed resume attempts
5. **Don't forget cleanup** - Old checkpoints consume disk space

---

## Summary

### Manual Resume
- ✅ On-demand recovery
- ✅ Full control
- ✅ Lock-protected
- 📝 Requires manual trigger

### Auto-Resume
- ✅ Automatic detection
- ✅ Automatic recovery
- ✅ Configurable behavior
- ✅ Background monitoring
- ✅ Production-ready

**Both features work together seamlessly for complete workflow resilience!** 🚀

---

**Version:** 0.9.0  
**Status:** ✅ Production Ready  
**Documentation:** Complete

