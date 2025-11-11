# Complete Guide to the @with_workflow_lock Decorator

**Developer-Friendly Reference for Workflow Lock Decorator**

---

## 📋 Table of Contents

1. [Quick Reference](#quick-reference)
2. [Basic Usage](#basic-usage)
3. [All Parameters Explained](#all-parameters-explained)
4. [Parameter Combinations](#parameter-combinations)
5. [Common Patterns](#common-patterns)
6. [Error Handling](#error-handling)
7. [Type Safety](#type-safety)
8. [Performance Considerations](#performance-considerations)
9. [Examples by Use Case](#examples-by-use-case)

---

## Quick Reference

### Minimal Example
```python
@with_workflow_lock(lock_manager)
def my_workflow():
    pass
```

### Full Signature
```python
@with_workflow_lock(
    lock_manager: PostgresLockManager,  # Required
    workflow_id: Optional[str] = None,  # Optional: defaults to function name
    blocking: bool = False,              # Optional: wait for lock?
    on_locked: str = "raise",            # Optional: "raise" | "return_none" | "return_dict"
    timeout_seconds: Optional[int] = None # Optional: max wait time
)
def my_workflow():
    pass
```

---

## Basic Usage

### Example 1: Simplest Form

```python
from framework import PostgresLockManager, with_workflow_lock

# Setup lock manager (do this once)
lock_mgr = PostgresLockManager("postgresql://user:pass@localhost/db")

# Decorate your function
@with_workflow_lock(lock_mgr)
def send_daily_email():
    """Only one instance will run at a time."""
    emails = get_all_emails()
    for email in emails:
        send(email)
    return len(emails)

# Use it normally
try:
    count = send_daily_email()
    print(f"Sent {count} emails")
except WorkflowAlreadyRunningError:
    print("Email sending already in progress")
```

**What happens:**
- ✅ First call: Acquires lock, runs function, releases lock
- ❌ Second call (while first is running): Raises `WorkflowAlreadyRunningError`
- Uses function name (`"send_daily_email"`) as workflow ID

---

## All Parameters Explained

### Parameter 1: `lock_manager` ⭐ Required

**What it is:** An instance of `PostgresLockManager` that manages database connections and locks.

**How to create:**
```python
# Basic
lock_mgr = PostgresLockManager("postgresql://user:pass@localhost/mydb")

# With options
lock_mgr = PostgresLockManager(
    "postgresql://user:pass@localhost/mydb",
    min_conn=2,              # Minimum connections in pool
    max_conn=20,             # Maximum connections in pool
    connection_timeout=60    # Timeout for getting connection
)

# With retry (for Docker/K8s)
from framework import create_lock_manager_with_retry
lock_mgr = create_lock_manager_with_retry(
    "postgresql://user:pass@localhost/mydb",
    max_attempts=5,
    delay=2.0
)
```

**Common mistakes:**
```python
# ❌ Creating new manager for each decorator
@with_workflow_lock(PostgresLockManager("..."))  # Don't do this!
def workflow1(): pass

@with_workflow_lock(PostgresLockManager("..."))  # Or this!
def workflow2(): pass

# ✅ Reuse single manager
lock_mgr = PostgresLockManager("...")

@with_workflow_lock(lock_mgr)
def workflow1(): pass

@with_workflow_lock(lock_mgr)
def workflow2(): pass
```

---

### Parameter 2: `workflow_id` (Optional, Default: function name)

**What it is:** A unique string identifier for this workflow.

**Default behavior:**
```python
@with_workflow_lock(lock_mgr)  # workflow_id = "process_payments"
def process_payments():
    pass

@with_workflow_lock(lock_mgr)  # workflow_id = "send_notifications"
def send_notifications():
    pass
```

**Custom ID:**
```python
@with_workflow_lock(lock_mgr, workflow_id="payment_processor_v2")
def process_payments():
    pass

@with_workflow_lock(lock_mgr, workflow_id="nightly_report")
def generate_report():
    pass
```

**When to use custom ID:**

1. **Versioning:**
   ```python
   @with_workflow_lock(lock_mgr, workflow_id="etl_pipeline_v3")
   def run_etl():
       pass
   ```

2. **Same workflow, different functions:**
   ```python
   @with_workflow_lock(lock_mgr, workflow_id="user_sync")
   def sync_from_ldap():
       pass
   
   @with_workflow_lock(lock_mgr, workflow_id="user_sync")
   def sync_from_api():
       pass
   # Both share same lock!
   ```

3. **Avoiding collisions:**
   ```python
   # Different environments
   @with_workflow_lock(lock_mgr, workflow_id=f"backup_{ENV}")
   def backup_database():
       pass
   ```

**⚠️ Important:** All decorators with the same `workflow_id` share the same lock!

---

### Parameter 3: `blocking` (Optional, Default: False)

**What it is:** Whether to wait for the lock if it's already held.

**`blocking=False` (Default) - Non-Blocking:**
```python
@with_workflow_lock(lock_mgr, blocking=False)  # or just don't specify
def quick_task():
    pass

# Behavior:
try:
    quick_task()  # Returns immediately if lock held
except WorkflowAlreadyRunningError:
    print("Task already running")
```

**`blocking=True` - Blocking (Wait Forever):**
```python
@with_workflow_lock(lock_mgr, blocking=True)
def important_task():
    pass

# Behavior:
important_task()  # Waits indefinitely until lock available
```

**⚠️ Warning:** `blocking=True` without timeout can wait forever! Use with timeout:

```python
@with_workflow_lock(
    lock_mgr,
    blocking=True,
    timeout_seconds=60  # Wait max 60 seconds
)
def important_task():
    pass
```

**Decision tree:**

```
Do you want to wait if workflow is running?
├─ NO  → blocking=False (default)
│        Raises error immediately if locked
│
└─ YES → blocking=True
         ├─ Wait forever? → Don't specify timeout_seconds
         └─ Wait limited time? → Add timeout_seconds=X
```

---

### Parameter 4: `on_locked` (Optional, Default: "raise")

**What it is:** What the decorator returns/does when lock cannot be acquired.

**Three modes available:**

#### Mode 1: "raise" (Default, Recommended) ⭐

```python
@with_workflow_lock(lock_mgr, on_locked="raise")
def process_data() -> dict:
    """Type-safe: Always returns dict or raises exception."""
    return {"status": "success", "count": 100}

# Usage:
try:
    result = process_data()
    # Type checker knows result is dict
    print(f"Processed {result['count']} items")
except WorkflowAlreadyRunningError:
    print("Already processing")
```

**Pros:**
- ✅ Type-safe
- ✅ Clear error handling
- ✅ Recommended by type checkers

**When to use:**
- Most cases!
- When you want explicit error handling
- When type safety matters

---

#### Mode 2: "return_none"

```python
from typing import Optional

@with_workflow_lock(lock_mgr, on_locked="return_none")
def process_data() -> Optional[dict]:
    """Returns None if locked."""
    return {"status": "success", "count": 100}

# Usage:
result = process_data()

if result is not None:
    print(f"Processed {result['count']} items")
else:
    print("Already processing (or check back later)")
```

**Pros:**
- ✅ Simpler code (no try/except)
- ✅ Good for non-critical workflows

**Cons:**
- ⚠️ Can't distinguish "locked" from other None returns
- ⚠️ Requires Optional return type

**When to use:**
- Non-critical background jobs
- When you don't care if it's skipped
- When you prefer if/else over try/except

---

#### Mode 3: "return_dict" (Legacy)

```python
@with_workflow_lock(lock_mgr, on_locked="return_dict")
def process_data():
    """Returns status dict if locked."""
    return {"status": "success", "count": 100}

# Usage:
result = process_data()

if isinstance(result, dict) and result.get("status") == "already_running":
    print(f"Locked: {result['message']}")
else:
    print(f"Success: {result['count']}")
```

**Locked return value:**
```python
{
    "status": "already_running",
    "workflow_id": "process_data",
    "message": "Another instance of 'process_data' is currently running"
}
```

**Pros:**
- ✅ No exceptions
- ✅ Rich error info

**Cons:**
- ❌ Not type-safe (return type ambiguous)
- ❌ Must check result type every time
- ❌ Type checkers can't help you

**When to use:**
- Legacy code
- When you need the locked message
- When migrating from older version

---

### Parameter 5: `timeout_seconds` (Optional, Default: None)

**What it is:** Maximum time to wait for lock acquisition (only works with `blocking=True`).

**Values:**
- `None` (default): No timeout, wait forever (or until lock released)
- `0`: Try once, return immediately (equivalent to `blocking=False`)
- `> 0`: Wait up to N seconds

**Examples:**

```python
# No timeout - wait forever
@with_workflow_lock(lock_mgr, blocking=True)
def task1():
    pass

# 30 second timeout
@with_workflow_lock(lock_mgr, blocking=True, timeout_seconds=30)
def task2():
    pass

# Try once (equivalent to blocking=False)
@with_workflow_lock(lock_mgr, blocking=True, timeout_seconds=0)
def task3():
    pass
```

**⚠️ Important:** `timeout_seconds` is **ignored** when `blocking=False`:

```python
# timeout_seconds has NO EFFECT here
@with_workflow_lock(
    lock_mgr,
    blocking=False,  # Non-blocking
    timeout_seconds=30  # ← Ignored!
)
def task():
    pass
```

**Recommended patterns:**

```python
# ✅ Good: Blocking with timeout
@with_workflow_lock(lock_mgr, blocking=True, timeout_seconds=60)
def task(): pass

# ✅ Good: Non-blocking (explicit)
@with_workflow_lock(lock_mgr, blocking=False)
def task(): pass

# ⚠️ Confusing: Non-blocking with timeout (timeout ignored)
@with_workflow_lock(lock_mgr, blocking=False, timeout_seconds=60)
def task(): pass
```

---

## Parameter Combinations

### Combination Matrix

| blocking | timeout_seconds | Behavior |
|----------|----------------|----------|
| False | None | ✅ Try once, return immediately |
| False | 0 | ✅ Same as above (timeout ignored) |
| False | > 0 | ⚠️ Same as above (timeout ignored) |
| True | None | ⚠️ Wait forever (risky!) |
| True | 0 | ✅ Try once, return immediately |
| True | > 0 | ✅ Wait up to N seconds (recommended) |

### Recommended Combinations

**Pattern 1: Non-Blocking (Most Common)**
```python
@with_workflow_lock(
    lock_mgr,
    workflow_id="my_task",
    blocking=False,  # or omit (default)
    on_locked="raise"
)
def my_task():
    pass
```
**Use for:** Most use cases, scheduled jobs, API endpoints

---

**Pattern 2: Blocking with Timeout (Recommended for Critical Tasks)**
```python
@with_workflow_lock(
    lock_mgr,
    workflow_id="critical_task",
    blocking=True,
    timeout_seconds=60,
    on_locked="raise"
)
def critical_task():
    pass
```
**Use for:** Critical workflows that should wait, but not forever

---

**Pattern 3: Silent Skip (Background Jobs)**
```python
@with_workflow_lock(
    lock_mgr,
    workflow_id="cleanup",
    blocking=False,
    on_locked="return_none"
)
def cleanup_old_files():
    pass

# Usage:
if cleanup_old_files():
    print("Cleanup done")
else:
    print("Cleanup skipped (already running)")
```
**Use for:** Non-critical background jobs, cron tasks

---

**Pattern 4: Wait with Retry Info**
```python
@with_workflow_lock(
    lock_mgr,
    workflow_id="report",
    blocking=True,
    timeout_seconds=5,
    on_locked="return_dict"
)
def generate_report():
    pass

# Usage:
result = generate_report()
if result.get("status") == "already_running":
    return {
        "message": result["message"],
        "retry_after": 300  # seconds
    }
```
**Use for:** API endpoints, user-facing operations

---

## Common Patterns

### Pattern: Per-Resource Locks

**Problem:** Want separate locks for each user/resource.

**❌ Doesn't work with decorator (all share same ID):**
```python
@with_workflow_lock(lock_mgr, workflow_id="process_user")
def process_user(user_id):
    pass

process_user(123)  # Gets lock
process_user(456)  # Waits! But they're different users!
```

**✅ Solution: Use direct API:**
```python
def process_user(user_id):
    workflow_id = f"process_user_{user_id}"  # Dynamic ID
    
    with lock_mgr.acquire_workflow_lock(workflow_id) as acquired:
        if acquired:
            # Process user
            data = fetch_user(user_id)
            process(data)
            return True
        else:
            return False

process_user(123)  # Lock: "process_user_123"
process_user(456)  # Lock: "process_user_456" - independent!
```

---

### Pattern: Conditional Lock

**Problem:** Only lock under certain conditions.

**Solution:**
```python
def process_item(item, require_lock=True):
    if require_lock:
        workflow_id = f"process_item_{item.id}"
        with lock_mgr.acquire_workflow_lock(workflow_id) as acquired:
            if not acquired:
                return False
            return _do_process(item)
    else:
        return _do_process(item)

def _do_process(item):
    # Actual processing logic
    pass
```

---

### Pattern: Lock with Health Check

**Problem:** Long-running workflow needs to verify lock still held.

```python
@with_workflow_lock(
    lock_mgr,
    workflow_id="long_batch",
    blocking=False,
    on_locked="raise"
)
def process_large_batch():
    items = fetch_all_items()  # Millions of items
    
    for i, batch in enumerate(chunk(items, 1000)):
        # Check lock every 100 batches
        if i % 100 == 0:
            if not lock_mgr.verify_lock_still_held("long_batch"):
                raise RuntimeError(
                    "Lost database connection! Lock released! "
                    "Another instance may have started!"
                )
        
        process_batch(batch)
    
    return len(items)
```

---

## Error Handling

### Exception Types

**1. WorkflowAlreadyRunningError**
- Raised when: Lock couldn't be acquired (and `on_locked="raise"`)
- Inherits from: `WorkflowExecutionError`

```python
from framework import WorkflowAlreadyRunningError

@with_workflow_lock(lock_mgr, on_locked="raise")
def task():
    pass

try:
    task()
except WorkflowAlreadyRunningError as e:
    logger.warning(f"Workflow already running: {e}")
    # Handle gracefully
```

---

**2. TypeError**
- Raised when: Invalid `lock_manager` parameter
- Raised at: Decoration time (when decorator is applied)

```python
# Raises TypeError immediately
@with_workflow_lock(None)  # ← Error here
def task():
    pass
```

---

**3. ValueError**
- Raised when: Invalid parameter values
- Raised at: Decoration time

```python
# Raises ValueError immediately
@with_workflow_lock(lock_mgr, on_locked="invalid")  # ← Error here
def task():
    pass
```

---

**4. RuntimeError**
- Raised when: Lock manager closed
- Raised at: Execution time

```python
lock_mgr = PostgresLockManager("...")
lock_mgr.close()

@with_workflow_lock(lock_mgr)  # ← RuntimeError here
def task():
    pass
```

---

### Error Handling Best Practices

**Pattern 1: Specific Handling**
```python
from framework import WorkflowAlreadyRunningError

@with_workflow_lock(lock_mgr, on_locked="raise")
def critical_task():
    pass

try:
    result = critical_task()
except WorkflowAlreadyRunningError:
    # Specific handling for lock failure
    logger.info("Task already running, will retry later")
    schedule_retry(delay=300)
except Exception as e:
    # Handle other errors
    logger.error(f"Task failed: {e}")
    send_alert(e)
    raise
```

---

**Pattern 2: Retry with Backoff**
```python
import time

@with_workflow_lock(
    lock_mgr,
    blocking=True,
    timeout_seconds=5,
    on_locked="raise"
)
def task():
    pass

max_retries = 3
for attempt in range(max_retries):
    try:
        result = task()
        break  # Success
    except WorkflowAlreadyRunningError:
        if attempt < max_retries - 1:
            wait = 2 ** attempt  # Exponential backoff
            logger.info(f"Retry {attempt + 1}/{max_retries} in {wait}s")
            time.sleep(wait)
        else:
            logger.error("Max retries exceeded")
            raise
```

---

## Type Safety

### Python 3.10+ Type Preservation

**The decorator preserves function signatures on Python 3.10+:**

```python
@with_workflow_lock(lock_mgr)
def process(user_id: int, action: str) -> dict:
    return {"user": user_id, "action": action}

# Type checkers see:
# process(user_id: int, action: str) -> dict
```

**On Python < 3.10:**
```python
# Type checkers see:
# process(*args, **kwargs) -> Any
```

---

### Type-Safe Patterns

**Pattern 1: Always Return Same Type (Recommended)**
```python
from typing import TypedDict

class Result(TypedDict):
    status: str
    count: int

@with_workflow_lock(lock_mgr, on_locked="raise")
def process() -> Result:
    """Type-safe: Always returns Result or raises exception."""
    return {"status": "success", "count": 100}

# Usage:
try:
    result = process()
    # Type checker knows result is Result
    count: int = result["count"]
except WorkflowAlreadyRunningError:
    # Handle locked case
    pass
```

---

**Pattern 2: Optional Return**
```python
from typing import Optional

@with_workflow_lock(lock_mgr, on_locked="return_none")
def process() -> Optional[dict]:
    """Returns None if locked."""
    return {"status": "success"}

# Usage:
result = process()
if result is not None:
    # Type checker knows result is dict here
    print(result["status"])
```

---

## Performance Considerations

### Lock Acquisition Speed

**Fast Operations (< 1ms):**
- Checking if lock is held
- Acquiring uncontested lock
- Releasing lock

**Slower Operations:**
- Getting connection from pool (if pool exhausted)
- Database network latency

---

### Optimizing for Performance

**1. Reuse Lock Manager**
```python
# ✅ Good - Single instance, shared connection pool
lock_mgr = PostgresLockManager("...", min_conn=5, max_conn=20)

@with_workflow_lock(lock_mgr)
def task1(): pass

@with_workflow_lock(lock_mgr)
def task2(): pass
```

**2. Tune Connection Pool**
```python
# For high-concurrency
lock_mgr = PostgresLockManager(
    "...",
    min_conn=10,    # More idle connections
    max_conn=50,    # Higher ceiling
    connection_timeout=60
)
```

**3. Use Non-Blocking for Quick Checks**
```python
# ✅ Returns immediately if locked
@with_workflow_lock(lock_mgr, blocking=False)
def quick_task():
    pass
```

---

## Examples by Use Case

### Use Case 1: Cron Job (Multiple Servers)

```python
@with_workflow_lock(
    lock_mgr,
    workflow_id="daily_cleanup",
    blocking=False,
    on_locked="return_none"
)
def cleanup_old_files():
    """Runs daily on multiple servers, but only one actually executes."""
    files = find_old_files()
    for file in files:
        delete(file)
    return len(files)

# In cron: */5 * * * * python cleanup.py
if __name__ == "__main__":
    count = cleanup_old_files()
    if count:
        print(f"Cleaned up {count} files")
    else:
        print("Cleanup already running on another server")
```

---

### Use Case 2: API Endpoint

```python
from flask import Flask, jsonify

app = Flask(__name__)

@with_workflow_lock(
    lock_mgr,
    workflow_id="reindex_search",
    blocking=True,
    timeout_seconds=5,
    on_locked="raise"
)
def reindex_search():
    """Reindex search - takes 10 minutes."""
    rebuild_index()
    return {"status": "complete"}

@app.route("/api/reindex", methods=["POST"])
def api_reindex():
    try:
        result = reindex_search()
        return jsonify(result), 200
    except WorkflowAlreadyRunningError:
        return jsonify({
            "error": "Reindex already in progress",
            "retry_after": 600
        }), 409

if __name__ == "__main__":
    app.run()
```

---

### Use Case 3: Background Worker

```python
import time

@with_workflow_lock(
    lock_mgr,
    workflow_id="email_sender",
    blocking=True,
    timeout_seconds=30,
    on_locked="return_none"
)
def send_pending_emails():
    """Process email queue - multiple workers safe."""
    emails = get_pending_emails()
    for email in emails:
        send(email)
        mark_sent(email.id)
    return len(emails)

# Worker loop
while True:
    count = send_pending_emails()
    if count:
        print(f"Sent {count} emails")
    time.sleep(60)  # Check every minute
```

---

## Summary

### Decision Tree

```
Choose decorator parameters:

1. Do you need a custom workflow ID?
   ├─ NO  → workflow_id=None (uses function name)
   └─ YES → workflow_id="your_id"

2. Should it wait if locked?
   ├─ NO  → blocking=False (default)
   └─ YES → blocking=True
            └─ How long?
               ├─ Forever → timeout_seconds=None
               └─ Limited → timeout_seconds=N

3. What when locked?
   ├─ Raise exception → on_locked="raise" (recommended)
   ├─ Return None → on_locked="return_none"
   └─ Return dict → on_locked="return_dict"
```

### Quick Patterns

```python
# Most common: Non-blocking, raise on locked
@with_workflow_lock(lock_mgr)
def task(): pass

# Critical: Wait up to 60s
@with_workflow_lock(lock_mgr, blocking=True, timeout_seconds=60)
def critical(): pass

# Background: Skip if locked
@with_workflow_lock(lock_mgr, on_locked="return_none")
def background(): pass
```

---

**You're now an expert on the decorator!** 🎓

For more examples, see `examples/decorator_usage.py` in the repository.

**Happy decorating!** 🚀

