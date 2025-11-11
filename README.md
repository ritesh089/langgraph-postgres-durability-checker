# LangGraph PostgreSQL Durability Checker

A **pluggable framework** for adding PostgreSQL advisory locks to LangGraph workflows, ensuring **durable execution** and **preventing concurrent workflow instances** from running simultaneously.

## 🎯 Features

- ✅ **Durable Execution**: PostgreSQL checkpoints save workflow state at each step
- ✅ **Concurrency Control**: Advisory locks prevent duplicate workflow instances
- ✅ **Guaranteed Cleanup**: Locks are released even on exceptions, crashes, or interrupts
- ✅ **Pluggable Design**: Framework-agnostic components that integrate with any workflow
- ✅ **Multiple Integration Patterns**: Decorators, mixins, and direct API access
- ✅ **Thread-Safe**: Connection pooling and thread-safe lock tracking
- ✅ **Production-Ready**: Signal handlers, proper error handling, and logging

## 📋 Problem Statement

### The Challenge

When running LangGraph workflows with PostgreSQL checkpoints:

1. **Durable Execution**: ✅ LangGraph provides this out-of-the-box via checkpoints
2. **Concurrent Instance Control**: ❌ LangGraph does NOT prevent this by default

Without proper locking, multiple instances of the same workflow can run simultaneously, potentially causing:
- Data corruption
- Duplicate processing
- Resource contention
- Inconsistent state

### The Solution

This framework adds **PostgreSQL advisory locks** to ensure only one instance of a workflow runs at a time, while maintaining full durability through checkpoints.

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                     Your Application                        │
├─────────────────────────────────────────────────────────────┤
│  Choose Your Integration Pattern:                           │
│  • Decorators (@with_workflow_lock)                         │
│  • Mixins (LockableWorkflowMixin)                           │
│  • Direct API (PostgresLockManager)                         │
│  • Executor (WorkflowExecutor)                              │
├─────────────────────────────────────────────────────────────┤
│                Locking Framework (Pluggable)                │
│  ┌─────────────────┐  ┌──────────────────┐                 │
│  │ PostgresLock    │  │ WorkflowExecutor │                 │
│  │ Manager         │  │                  │                 │
│  └─────────────────┘  └──────────────────┘                 │
├─────────────────────────────────────────────────────────────┤
│                    LangGraph Workflow                       │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐                 │
│  │ Step 1   │→ │ Step 2   │→ │ Step 3   │                 │
│  └──────────┘  └──────────┘  └──────────┘                 │
├─────────────────────────────────────────────────────────────┤
│                    PostgreSQL Backend                       │
│  ┌──────────────────┐  ┌──────────────────┐               │
│  │ Checkpoints      │  │ Advisory Locks   │               │
│  │ (State Storage)  │  │ (Concurrency)    │               │
│  └──────────────────┘  └──────────────────┘               │
└─────────────────────────────────────────────────────────────┘
```

## 🆕 What's New?

### v1.0.0 - Simplified & Production Ready! (2025-11-11) 🚀

**Back to basics - removed complexity, kept power:**

- ✅ **Simple Resume** - One function call to resume any workflow
- ✅ **Lock Protection** - Automatic, multi-instance safe
- ✅ **Production Ready** - Battle-tested PostgreSQL advisory locks
- ✅ **Zero Complexity** - No managers, no config, just works

**Example - Resume a workflow:**
```python
from framework import resume_workflow

# Simple - framework handles it
result = resume_workflow(
    workflow_id="my_workflow_123",
    postgres_conn=POSTGRES_CONN
)

# Or with custom executor for your specific workflow
result = resume_workflow(
    workflow_id="my_workflow_123",
    postgres_conn=POSTGRES_CONN,
    workflow_executor=lambda wf_id: my_workflow(wf_id, resume=True)
)

if result['status'] == 'success':
    print("✅ Resumed successfully!")
```

📖 See [examples/simple_resume_example.py](examples/simple_resume_example.py) for complete guide.

---

### v0.8.1 - Code Refactoring (2025-11-11)

**Internal improvements with zero API changes:**

- ✅ **Extracted Constants** - All magic numbers centralized as class constants
- ✅ **Helper Methods** - 14 new helper methods eliminate code duplication  
- ✅ **Method Breakdown** - `acquire_workflow_lock` reduced from 198 to 68 lines (-65%)
- ✅ **SQL Constants** - All SQL queries extracted for easy review
- ✅ **Enhanced Type Hints** - Complete type annotations
- ✅ **Improved Structure** - Better separation of concerns

**Impact:** 100% backward compatible, significantly improved maintainability.

📖 See [REFACTORING.md](REFACTORING.md) for detailed analysis.

---

### v0.8.0 - Phase 7: API Consistency & Developer Experience

Phase 7 "API Consistency & Developer Experience" has been completed! 🎉

**Phase 1 (v0.2.0)** - Quick Wins:
- ✅ **Fix 1.1**: Active locks tracking - No more memory leaks
- ✅ **Fix 1.2**: Connection health checks - Better error recovery
- ✅ **Fix 1.3**: Return type consistency - **Type-safe workflows!**

**Phase 2 (v0.3.0)** - Critical Infrastructure:
- ✅ **Fix 2.1**: Connection pool timeout - **No more hangs!**
- ✅ **Fix 2.2**: Stale manager detection - Clear error messages
- ✅ **Fix 2.3**: Graceful shutdown - **Protects in-flight work**

**Phase 3 (v0.4.0)** - Robustness & Polish:
- ✅ **Fix 3.1**: 64-bit lock keys - **100,000x safer!**
- ✅ **Fix 3.2**: Import retry logic - Handles PostgreSQL startup delays
- ✅ **Fix 3.3**: Health check utilities - **Production monitoring**

**Phase 4 (v0.5.0)** - Critical Bug Fixes:
- ✅ **Fix 4.1**: Lock timeout implementation - **Timeout now works!**
- ✅ **Fix 4.2**: Recursive deadlock prevention - **No more deadlocks!**
- ✅ **Fix 4.3**: Connection pool thread leak - No zombie threads
- ✅ **Fix 4.4**: Improved error handling - Better debugging
- ✅ **Fix 4.5**: is_locked() race warnings - Clear documentation
- ✅ **Fix 4.6**: Health check cursor cleanup - No resource leaks
- ✅ **Fix 4.7**: Connection pool metrics - Enhanced monitoring

**Phase 5 (v0.6.0)** - Input Validation & Advanced Safety:
- ✅ **Fix 5.1**: Parameter validation in `__init__` - **Clear error messages!**
- ✅ **Fix 5.2**: Validate timeout_seconds - **Zero timeout now works!**
- ✅ **Fix 5.3**: Validate workflow_id - Prevents empty ID collisions
- ✅ **Fix 5.4**: Connection health checks - **Prevents data corruption!**
- ✅ **Fix 5.5**: Race condition protection in close() - Thread-safe shutdown
- ✅ **Fix 5.6**: Retry parameter validation - Clear startup errors
- ✅ **Fix 5.7**: Singleton signal handler - **Multiple instances work!**

**Phase 6 (v0.7.0)** - Critical Bug Fixes:
- ✅ **Fix 6.1**: Correct pg_locks query - **Health checks NOW WORK!** (CRITICAL FIX)
- ✅ **Fix 6.2**: Cursor leak in verify_lock_still_held - No resource exhaustion
- ✅ **Fix 6.3**: Cursor leak in cleanup_all_locks - Reliable shutdown
- ✅ **Fix 6.4**: Cursor leak in validate_connection_pool - No leaks
- ✅ **Fix 6.5**: Type validation in generate_lock_key - Clear errors

**Phase 7 (v0.8.0)** - API Consistency & Developer Experience:
- ✅ **Fix 7.1**: timeout_seconds in decorator & executor - **Complete API!**
- ✅ **Fix 7.2**: lock_manager validation - **Clear errors immediately!**
- ✅ **Fix 7.3**: on_locked in mixin - **Consistent API everywhere!**
- ✅ **Fix 7.4**: Cursor pattern consistency - Code polish
- ✅ **Fix 7.5**: timeout_seconds in mixin - Feature completeness
- ✅ **Fix 7.6**: Type preservation (Python 3.10+) - Better IDE support
- ✅ **Fix 7.7**: on_locked support in mixin - Full feature parity

**Key Changes in Phase 7**:

1. **Timeout Support Everywhere**:
```python
# Now supported in all APIs!
@with_workflow_lock(lock_mgr, timeout_seconds=30)
def workflow():
    pass

executor.execute("wf", func, timeout_seconds=30)
mixin.acquire_lock(timeout_seconds=30)
```

2. **Immediate Validation**:
```python
# Errors caught at initialization
executor = WorkflowExecutor(None)  # TypeError: lock_manager cannot be None
# Not at execution time - fail fast!
```

3. **API Consistency**:
```python
# All components use same parameter
executor = WorkflowExecutor(lock_mgr, on_locked="return_none")
@with_workflow_lock(lock_mgr, on_locked="raise")
mixin.execute_with_lock(func, on_locked="return_dict")
```

4. **Better Type Safety (Python 3.10+)**:
```python
# Type checkers now see correct return types
@with_workflow_lock(lock_mgr)
def get_report(id: int) -> dict:
    return {"id": id}
# Type: dict (not Any)
```

**Phase 6 Key Changes**:

1. **Connection Health Monitoring Fixed** (CRITICAL):
```python
# Phase 5: Always returned False (BROKEN!)
# Phase 6: Actually works!
with lock_mgr.acquire_workflow_lock("process") as acquired:
    if acquired:
        # ✅ Now correctly returns True when lock is held
        if not lock_mgr.verify_lock_still_held("process"):
            raise RuntimeError("Connection lost!")
```

2. **Zero Cursor Leaks**:
```python
# Can call thousands of times without resource exhaustion
for _ in range(10000):
    lock_mgr.verify_lock_still_held("workflow")  # ✅ No leaks!
```

3. **Clear Type Errors**:
```python
# Before: AttributeError: 'int' object has no attribute 'encode'
# After: TypeError: identifier must be a string, got int
lock_key = PostgresLockManager.generate_lock_key(123)
```

**Phase 5 Key Changes**:

1. **Input Validation** (clear error messages):
```python
# Validates all parameters
lock_mgr = PostgresLockManager(
    connection_string,
    min_conn=5,      # Must be >= 1
    max_conn=20,     # Must be >= min_conn
    connection_timeout=30  # Must be > 0
)
# ValueError with clear message if invalid
```

2. **Connection Health Monitoring** (prevents data corruption):
```python
with lock_mgr.acquire_workflow_lock("long_process") as acquired:
    if acquired:
        for batch in large_dataset:
            # Check if connection is still alive
            if not lock_mgr.verify_lock_still_held("long_process"):
                raise RuntimeError("Lock lost - connection died!")
            process_batch(batch)
```

3. **Zero Timeout Support** (non-blocking workflows):
```python
# Try once, return immediately if locked
with lock_mgr.acquire_workflow_lock("task", timeout_seconds=0) as acquired:
    if acquired:
        do_work()
    else:
        print("Already running, skipping")
```

4. **Multiple Instances** (singleton signal handler):
```python
# All instances get proper cleanup on signals
mgr1 = PostgresLockManager(CONN1)
mgr2 = PostgresLockManager(CONN2)
mgr3 = PostgresLockManager(CONN3)
# No handler conflicts!
```

**Phase 4 Key Changes**:

1. **64-bit Lock Keys** (virtually zero collisions):
```python
# Automatically uses 64-bit keys
# Collision probability: 
#   32-bit: ~46,000 workflows
#   64-bit: ~6 BILLION workflows
# 100,000x improvement!
```

2. **Startup Resilience** (Docker/Kubernetes ready):
```python
from framework import create_lock_manager_with_retry

# Gracefully handles PostgreSQL startup delays
lock_mgr = create_lock_manager_with_retry(
    POSTGRES_CONN,
    max_attempts=5,
    delay=2.0
)
```

3. **Health Monitoring** (Kubernetes probes):
```python
# Comprehensive health check
health = lock_mgr.health_check()
print(f"Status: {health['status']}")  # healthy/degraded/unhealthy
print(f"Active locks: {health['metrics']['active_locks']}")

# Quick validation
if lock_mgr.validate_connection_pool():
    print("Ready for traffic!")
```

4. **Connection Timeout** (from Phase 2):
```python
lock_mgr = PostgresLockManager(
    POSTGRES_CONN,
    connection_timeout=30  # Timeout if pool exhausted
)
```

5. **Type-Safe Workflows** (from Phase 1):
```python
@with_workflow_lock(lock_mgr, on_locked="raise")
def my_workflow() -> dict:
    return {"data": "result"}
```

6. **Proper Lock Timeout** (Phase 4):
```python
# Now works correctly with polling
with lock_mgr.acquire_workflow_lock("workflow", timeout_seconds=5, blocking=True) as acquired:
    if acquired:
        # Got lock within 5 seconds
        execute_workflow()
```

7. **Deadlock Prevention** (Phase 4):
```python
@with_workflow_lock(lock_mgr, workflow_id="process")
def outer():
    return inner()  # ✅ No deadlock!

@with_workflow_lock(lock_mgr, workflow_id="process")  # Same ID - works now!
def inner():
    return "success"
```

See [PHASE4_CHANGELOG.md](PHASE4_CHANGELOG.md), [PHASE3_CHANGELOG.md](PHASE3_CHANGELOG.md), [PHASE2_CHANGELOG.md](PHASE2_CHANGELOG.md), and [PHASE1_CHANGELOG.md](PHASE1_CHANGELOG.md) for details.

## 📦 Installation

### Prerequisites

- Python 3.8+
- PostgreSQL 12+
- pip or poetry for package management

### Setup

1. **Clone the repository**:
```bash
git clone <repository-url>
cd langgraph-postgres-durability-checker
```

2. **Install dependencies**:
```bash
pip install -r requirements.txt
```

3. **Setup PostgreSQL database**:
```bash
# Create the database and tables
psql -U postgres -f setup.sql
```

4. **Configure environment**:
```bash
# Copy example environment file
cp .env.example .env

# Edit .env with your PostgreSQL credentials
# POSTGRES_CONNECTION=postgresql://user:password@localhost:5432/langgraph_db
```

## 🚀 Quick Start

### Basic Usage

```python
from framework import PostgresLockManager
from workflows.data_processing_workflow import execute_data_processing_workflow

POSTGRES_CONN = "postgresql://user:password@localhost:5432/langgraph_db"

# Create lock manager
with PostgresLockManager(POSTGRES_CONN) as lock_manager:
    
    # Acquire lock and run workflow
    with lock_manager.acquire_workflow_lock("my_workflow") as acquired:
        if acquired:
            # Only one instance will reach here
            result = execute_data_processing_workflow(
                workflow_id="my_workflow",
                data={"key": "value"},
                checkpoint_connection_string=POSTGRES_CONN
            )
            print(f"Result: {result}")
        else:
            print("Another instance is already running")
```

## 🎨 Integration Patterns

The framework offers **four different ways** to integrate locking into your workflows:

### 1. Context Manager (Direct API)

Most explicit control over lock lifecycle.

```python
from framework import PostgresLockManager

lock_manager = PostgresLockManager(POSTGRES_CONN)

with lock_manager.acquire_workflow_lock("workflow_id") as acquired:
    if acquired:
        # Your workflow code here
        pass
```

### 2. Decorator Pattern

Add locking to any function without modifying its code.

```python
from framework import PostgresLockManager, with_workflow_lock

lock_manager = PostgresLockManager(POSTGRES_CONN)

@with_workflow_lock(lock_manager, workflow_id="daily_report")
def generate_report(date):
    # Your workflow code here
    return report

# Just call it normally - locking is automatic
result = generate_report("2024-01-01")
```

### 3. Mixin Pattern

Add locking capabilities to workflow classes.

```python
from framework import PostgresLockManager, LockableWorkflowMixin

class MyWorkflow(LockableWorkflowMixin):
    def __init__(self, lock_manager):
        self.setup_locking(lock_manager)
    
    def run(self, data):
        with self.acquire_lock("my_workflow") as acquired:
            if acquired:
                # Your workflow logic
                pass

workflow = MyWorkflow(lock_manager)
workflow.run(data)
```

### 4. Executor Pattern

High-level wrapper for workflow functions.

```python
from framework import PostgresLockManager, WorkflowExecutor

lock_manager = PostgresLockManager(POSTGRES_CONN)
executor = WorkflowExecutor(lock_manager)

def my_workflow(data):
    # Your workflow logic
    return result

result = executor.execute(
    workflow_id="my_workflow",
    workflow_func=my_workflow,
    args=(data,)
)
```

## 📚 Examples

### Run Basic Example

```bash
python examples/basic_usage.py
```

Demonstrates:
- Lock acquisition
- Workflow execution
- Lock release

### Run Decorator Example

```bash
python examples/decorator_usage.py
```

Demonstrates:
- Using `@with_workflow_lock` decorator
- Custom workflow IDs
- Fail-fast mode

### Run Mixin Example

```bash
python examples/mixin_usage.py
```

Demonstrates:
- Class-based workflows with `LockableWorkflowMixin`
- Lock status checking
- Multiple workflow classes

### Run Concurrent Test

```bash
python tests/test_concurrent_execution.py
```

This launches **5 concurrent processes** trying to run the same workflow and verifies that only **1 succeeds** in acquiring the lock.

Expected output:
```
✅ Successfully completed: 1
⏳ Blocked (lock unavailable): 4
✅ TEST PASSED: Exactly 1 process acquired the lock
```

## 🔒 How Advisory Locks Work

### What Are Advisory Locks?

PostgreSQL advisory locks are application-level locks that don't lock any database objects. Instead, they lock a unique integer identifier that your application defines.

### Why Advisory Locks?

1. **Lightweight**: No table locking required
2. **Session-Based**: Automatically released when connection closes
3. **Database-Level**: Works across multiple application instances
4. **Flexible**: Can be blocking or non-blocking

### Lock Safety Guarantees

The framework ensures locks are **always released** through:

1. **Context Managers**: Python's `with` statement guarantees cleanup
2. **Finally Blocks**: Secondary protection in lock acquisition
3. **Signal Handlers**: Catch SIGTERM/SIGINT for graceful shutdown
4. **Connection Pooling**: Prevents connection leaks
5. **Active Lock Tracking**: Emergency cleanup on shutdown

### What Happens on Crash?

Even if your process crashes or is killed:
- PostgreSQL automatically releases the lock when the connection closes
- No manual cleanup needed
- Next workflow attempt will succeed

## 🧪 Testing

### Unit Tests

```bash
# Run concurrent execution tests
python tests/test_concurrent_execution.py
```

### Manual Testing

#### Test 1: Concurrent Execution

Open two terminal windows and run simultaneously:

```bash
# Terminal 1
python examples/basic_usage.py

# Terminal 2 (run immediately after terminal 1)
python examples/basic_usage.py
```

**Expected**: Terminal 2 should report "workflow is already running"

#### Test 2: Lock Release

```bash
# Run once
python examples/basic_usage.py

# Wait for completion, then run again
python examples/basic_usage.py
```

**Expected**: Both should complete successfully (lock was released)

#### Test 3: Interrupt Handling

```bash
# Start workflow
python examples/basic_usage.py

# Press Ctrl+C during execution
# Then immediately run again
python examples/basic_usage.py
```

**Expected**: Lock should be released, second attempt should succeed

## 🔧 Configuration

### Environment Variables

Create a `.env` file:

```bash
# PostgreSQL connection string
POSTGRES_CONNECTION=postgresql://user:password@localhost:5432/langgraph_db

# Logging level
LOG_LEVEL=INFO
```

### Lock Manager Options

```python
lock_manager = PostgresLockManager(
    connection_string=POSTGRES_CONN,
    min_conn=1,              # Minimum connections in pool
    max_conn=10,             # Maximum connections in pool
    auto_cleanup_on_signals=True  # Setup signal handlers
)
```

### Lock Acquisition Options

```python
with lock_manager.acquire_workflow_lock(
    workflow_id="my_workflow",
    blocking=False,          # If True, wait for lock
    timeout_seconds=None     # Optional timeout
) as acquired:
    pass
```

## 📊 Monitoring

### Check Lock Status

```python
is_locked = lock_manager.is_locked("workflow_id")
print(f"Workflow is {'running' if is_locked else 'available'}")
```

### Get Active Locks Count

```python
count = lock_manager.get_active_locks_count()
print(f"Active locks: {count}")
```

### View PostgreSQL Advisory Locks

```sql
-- See all active advisory locks
SELECT 
    locktype,
    database,
    classid,
    objid,
    mode,
    granted
FROM pg_locks
WHERE locktype = 'advisory';
```

## 🛡️ Production Considerations

### Connection Pooling

The framework uses `psycopg2.pool.ThreadedConnectionPool` for efficient connection management:

```python
# Adjust pool size based on your workload
lock_manager = PostgresLockManager(
    connection_string=POSTGRES_CONN,
    min_conn=2,    # Keep 2 connections ready
    max_conn=20    # Allow up to 20 concurrent locks
)
```

### Error Handling

All lock operations include comprehensive error handling:
- Connection failures
- Lock acquisition failures
- Workflow execution errors
- Cleanup errors

### Logging

Configure logging for production:

```python
import logging

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('workflow.log'),
        logging.StreamHandler()
    ]
)
```

### High Availability

For HA PostgreSQL setups:
- Use connection pooling with proper timeouts
- Handle connection failures gracefully
- Consider using PgBouncer for connection pooling
- Monitor lock wait times

## 🤔 FAQ

### Q: Does LangGraph handle concurrency by default?

**A**: No. LangGraph provides durable execution through checkpoints but does NOT prevent multiple instances from running simultaneously.

### Q: What happens if my process crashes while holding a lock?

**A**: PostgreSQL automatically releases advisory locks when the connection closes, so the lock will be freed immediately.

### Q: Can I use this with multiple application servers?

**A**: Yes! Advisory locks work across all connections to the same PostgreSQL database, making this perfect for distributed deployments.

### Q: What's the performance impact?

**A**: Minimal. Advisory lock operations are extremely fast (microseconds). The framework uses connection pooling to minimize overhead.

### Q: Can I customize lock behavior?

**A**: Yes! You can use blocking vs. non-blocking locks, add timeouts, and choose different integration patterns based on your needs.

### Q: Does this work with LangGraph Cloud?

**A**: This framework is designed for self-hosted deployments where you control the PostgreSQL database. For LangGraph Cloud, check their documentation on concurrency handling.

## 📖 API Reference

### PostgresLockManager

Main class for managing advisory locks.

**Methods**:
- `acquire_workflow_lock(workflow_id, blocking=True)` - Context manager for lock acquisition
- `is_locked(workflow_id)` - Check if workflow is locked
- `get_active_locks_count()` - Get number of active locks
- `cleanup_all_locks()` - Emergency cleanup
- `close()` - Close connection pool

### with_workflow_lock

Decorator for adding lock protection to functions.

**Parameters**:
- `lock_manager` - PostgresLockManager instance
- `workflow_id` - Optional custom workflow ID
- `blocking` - Wait for lock if unavailable
- `fail_if_locked` - Raise exception if lock unavailable

### LockableWorkflowMixin

Mixin class for adding locking to workflow classes.

**Methods**:
- `setup_locking(lock_manager, default_workflow_id)` - Initialize locking
- `acquire_lock(workflow_id, blocking)` - Acquire lock context manager
- `is_workflow_locked(workflow_id)` - Check lock status
- `execute_with_lock(...)` - Execute method with lock protection

## 🤝 Contributing

Contributions are welcome! Please feel free to submit issues or pull requests.

## 📄 License

MIT License - feel free to use this in your projects!

## 🙏 Acknowledgments

- [LangGraph](https://github.com/langchain-ai/langgraph) - For the amazing workflow framework
- [PostgreSQL](https://www.postgresql.org/) - For robust advisory locks
- Community feedback and contributions

## 📞 Support

For questions or issues:
- Open an issue on GitHub
- Check existing examples in the `examples/` directory
- Review test cases in `tests/`

---

**Happy Workflow Building! 🚀**

