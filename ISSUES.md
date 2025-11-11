# Known Issues and Edge Cases

This document outlines potential bugs, edge cases, and areas for improvement in the LangGraph PostgreSQL durability checker framework, specifically focusing on the `@with_workflow_lock` decorator and `PostgresLockManager`.

**Status**: 🔍 Analysis Complete - Fixes Required
**Last Updated**: 2025-11-11

---

## 🔴 Critical Issues

### 1. Lock Manager Lifecycle Management - Stale Reference Bug

**Severity**: 🔴 CRITICAL  
**Likelihood**: HIGH  
**Impact**: Complete failure of decorated functions

**Description**:
The decorator captures a reference to the lock manager at module import time (decoration time). If the lock manager is closed or recreated, decorated functions continue to reference the old, closed instance.

**Affected Code**:
- `framework/workflow_executor.py` lines 136-165
- `examples/decorator_usage.py` line 36

**Failure Scenario**:
```python
lock_manager = PostgresLockManager(POSTGRES_CONN)

@with_workflow_lock(lock_manager, workflow_id="report")
def generate_report():
    return "report data"

lock_manager.close()  # Close the connection pool

# Later in the code...
generate_report()  # ❌ CRASH: PoolError - connection pool is closed
```

**Error Message**:
```
psycopg2.pool.PoolError: connection pool is closed
```

**Root Cause**:
- Decorator closure captures lock_manager reference at decoration time
- Python doesn't update the reference when the variable is reassigned
- No validation that the lock manager is still alive/open

**Recommended Fix**:
```python
# Option A: Use lazy initialization with a getter function
def with_workflow_lock(lock_manager_getter: Callable[[], PostgresLockManager], ...):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            lock_mgr = lock_manager_getter()  # Get fresh reference
            with lock_mgr.acquire_workflow_lock(...) as acquired:
                # ...
                
# Option B: Add health check in wrapper
def wrapper(*args, **kwargs):
    if hasattr(lock_manager.connection_pool, 'closed') and lock_manager.connection_pool.closed:
        raise RuntimeError("Lock manager connection pool is closed")
    # Continue...
```

---

### 2. Connection Pool Exhaustion - Indefinite Blocking

**Severity**: 🔴 CRITICAL  
**Likelihood**: MEDIUM  
**Impact**: Application hang/deadlock

**Description**:
When the connection pool is exhausted, `getconn()` blocks indefinitely waiting for an available connection. No timeout mechanism exists.

**Affected Code**:
- `framework/lock_manager.py` line 144

**Failure Scenario**:
```python
lock_manager = PostgresLockManager(POSTGRES_CONN, min_conn=1, max_conn=10)

@with_workflow_lock(lock_manager)
def long_running_task():
    time.sleep(60)  # Holds connection for 60 seconds

# Launch 11 concurrent threads
threads = [threading.Thread(target=long_running_task) for _ in range(11)]
for t in threads:
    t.start()

# Thread #11 HANGS FOREVER waiting for a connection from the pool
```

**Root Cause**:
- `psycopg2.pool.ThreadedConnectionPool.getconn()` has no timeout parameter
- When pool is exhausted, it blocks indefinitely
- No circuit breaker or fallback mechanism

**Recommended Fix**:
```python
@contextmanager
def acquire_workflow_lock(self, workflow_id: str, ...):
    conn = None
    try:
        # Add timeout logic
        import threading
        conn_event = threading.Event()
        conn_result = [None]
        
        def get_conn():
            try:
                conn_result[0] = self.connection_pool.getconn()
            except Exception as e:
                conn_result[0] = e
            finally:
                conn_event.set()
        
        thread = threading.Thread(target=get_conn)
        thread.daemon = True
        thread.start()
        
        if not conn_event.wait(timeout=30):  # 30 second timeout
            logger.error("Connection pool timeout - no connections available")
            yield False
            return
            
        conn = conn_result[0]
        if isinstance(conn, Exception):
            raise conn
            
        # Continue with lock acquisition...
```

---

### 3. Return Type Inconsistency - Breaking Type Safety

**Severity**: 🔴 CRITICAL  
**Likelihood**: HIGH  
**Impact**: Runtime type errors, unpredictable behavior

**Description**:
The decorated function returns different types depending on whether the lock was acquired, breaking type contracts and making code unpredictable.

**Affected Code**:
- `framework/workflow_executor.py` lines 146-162

**Failure Scenario**:
```python
@with_workflow_lock(lock_manager, workflow_id="report")
def generate_report(date: str) -> dict:
    """Returns report data dictionary."""
    return {"date": date, "data": [...], "total": 100}

# Case 1: Lock acquired
result = generate_report("2024-01-01")
# Returns: {"date": "2024-01-01", "data": [...], "total": 100}
print(result["total"])  # ✅ Works: 100

# Case 2: Lock NOT acquired (another instance running)
result = generate_report("2024-01-01")
# Returns: {"status": "already_running", "workflow_id": "report", ...}
print(result["total"])  # ❌ KeyError: 'total'
```

**Root Cause**:
- Function returns actual result when lock is acquired
- Function returns `{"status": "already_running", ...}` dict when lock is not acquired
- These are incompatible types with different keys
- No way to distinguish without checking for "status" key

**Impact**:
- Type hints become meaningless
- Static type checkers (mypy, pyright) cannot catch errors
- Defensive coding required everywhere
- Unexpected KeyError crashes

**Recommended Fix**:
```python
# Option A: Always raise exception when lock unavailable
def wrapper(*args, **kwargs):
    with lock_manager.acquire_workflow_lock(wf_id, blocking=blocking) as acquired:
        if not acquired:
            raise WorkflowAlreadyRunningError(f"Workflow '{wf_id}' is already running")
        return func(*args, **kwargs)  # Only one return path

# Option B: Return Optional result with None when locked
def wrapper(*args, **kwargs) -> Optional[Any]:
    with lock_manager.acquire_workflow_lock(wf_id, blocking=blocking) as acquired:
        if not acquired:
            return None
        return func(*args, **kwargs)
        
# Option C: Return a Result wrapper
@dataclass
class LockResult:
    success: bool
    value: Optional[Any] = None
    error: Optional[str] = None
```

---

## 🟡 High Priority Issues

### 4. Recursive Deadlock with Same Workflow ID

**Severity**: 🟡 HIGH  
**Likelihood**: LOW (but catastrophic when it happens)  
**Impact**: Complete deadlock, process hang

**Description**:
If a decorated function calls another decorated function with the same workflow_id, a deadlock occurs because PostgreSQL advisory locks are only reentrant within the same database connection, but each decorator call gets a new connection from the pool.

**Affected Code**:
- `framework/lock_manager.py` lines 106-213
- `framework/workflow_executor.py` lines 140-162

**Failure Scenario**:
```python
@with_workflow_lock(lock_manager, workflow_id="processing")
def outer_task():
    print("Outer task started")
    return inner_task()  # Calls another function with same workflow_id

@with_workflow_lock(lock_manager, workflow_id="processing")  # Same ID!
def inner_task():
    print("Inner task - will never print")
    return "done"

outer_task()  # ❌ DEADLOCK - hangs forever
```

**What Happens**:
1. `outer_task` gets connection #1 from pool
2. `outer_task` acquires lock on "processing" (key: 123456)
3. `outer_task` calls `inner_task`
4. `inner_task` gets connection #2 from pool
5. `inner_task` tries to acquire lock on "processing" (key: 123456)
6. Lock is already held by connection #1
7. `inner_task` BLOCKS waiting for lock
8. `outer_task` waits for `inner_task` to return
9. **DEADLOCK** - neither can proceed

**Root Cause**:
- PostgreSQL advisory locks are per-connection, not per-process
- Advisory locks ARE reentrant on the same connection
- But each decorator call gets a different connection from the pool
- No deadlock detection mechanism

**Recommended Fix**:
```python
# Option A: Use connection-local storage to track held locks
import threading

class PostgresLockManager:
    def __init__(self, ...):
        # ...
        self._thread_locks = threading.local()
        
    def acquire_workflow_lock(self, workflow_id, ...):
        lock_key = self.generate_lock_key(workflow_id)
        
        # Check if current thread already holds this lock
        if not hasattr(self._thread_locks, 'held_locks'):
            self._thread_locks.held_locks = set()
            
        if lock_key in self._thread_locks.held_locks:
            # Already holding lock - just yield True
            yield True
            return
            
        # Normal lock acquisition...
        
# Option B: Document and warn
def acquire_workflow_lock(self, workflow_id, ...):
    lock_key = self.generate_lock_key(workflow_id)
    
    # Check for potential deadlock
    if hasattr(self._thread_locks, 'held_locks'):
        if lock_key in self._thread_locks.held_locks:
            logger.warning(f"Recursive lock attempt detected for '{workflow_id}'")
```

---

### 5. Signal Handler Interrupting In-Progress Work

**Severity**: 🟡 HIGH  
**Likelihood**: MEDIUM  
**Impact**: Data corruption, inconsistent state

**Description**:
Signal handlers (SIGTERM, SIGINT) call `sys.exit(0)` immediately, which doesn't give the decorated function a chance to complete its work or clean up properly, potentially leaving data in an inconsistent state.

**Affected Code**:
- `framework/lock_manager.py` lines 76-79

**Failure Scenario**:
```python
@with_workflow_lock(lock_manager, workflow_id="payment_processing")
def process_payment(payment_id):
    # Step 1: Deduct from account
    db.execute("UPDATE accounts SET balance = balance - 100 WHERE id = 1")
    db.commit()
    
    # ⚡ SIGTERM received here!
    # Signal handler calls sys.exit(0)
    
    # Step 2: This NEVER executes!
    db.execute("UPDATE accounts SET balance = balance + 100 WHERE id = 2")
    db.commit()
    
    # Money has been deducted but not credited - DATA CORRUPTION!

# Process receives SIGTERM from orchestrator
process_payment(12345)
```

**What Happens**:
1. Signal handler catches SIGTERM/SIGINT
2. Calls `cleanup_all_locks()` - lock is released
3. Calls `sys.exit(0)` - process terminates immediately
4. Decorator's `finally` block executes (lock released)
5. But the **decorated function's work is incomplete**
6. Data is left in inconsistent state

**Root Cause**:
- Signal handlers execute asynchronously, interrupting code at any point
- `sys.exit(0)` terminates the process immediately
- No graceful shutdown period for in-flight work

**Recommended Fix**:
```python
class PostgresLockManager:
    def __init__(self, ...):
        self._shutdown_requested = threading.Event()
        
    def _setup_signal_handlers(self):
        def cleanup_handler(signum, frame):
            logger.warning(f"Received signal {signum}, initiating graceful shutdown...")
            self._shutdown_requested.set()
            
            # Give in-flight work time to complete
            grace_period = 30  # seconds
            logger.info(f"Waiting up to {grace_period}s for in-flight work to complete...")
            
            # Wait for active locks to be released
            start = time.time()
            while self.get_active_locks_count() > 0:
                if time.time() - start > grace_period:
                    logger.error("Grace period expired, forcing shutdown")
                    break
                time.sleep(0.5)
            
            self.cleanup_all_locks()
            sys.exit(0)
        
        signal.signal(signal.SIGTERM, cleanup_handler)
        signal.signal(signal.SIGINT, cleanup_handler)
```

---

### 6. Database Connection Failure During Lock Hold

**Severity**: 🟡 HIGH  
**Likelihood**: MEDIUM  
**Impact**: Orphaned locks, tracking desync

**Description**:
If the database connection fails while holding a lock (e.g., PostgreSQL restarts, network issue), the cleanup code may fail to release the lock properly, causing tracking state to become inconsistent.

**Affected Code**:
- `framework/lock_manager.py` lines 184-213

**Failure Scenario**:
```python
@with_workflow_lock(lock_manager, workflow_id="long_task")
def long_running_task():
    time.sleep(300)  # 5 minutes
    # PostgreSQL server restarts at 2.5 minutes
    return "done"

long_running_task()  # Connection dies mid-execution
```

**What Happens**:
1. Lock acquired successfully
2. Added to `_active_locks` set: `{(lock_key, conn), ...}`
3. Database connection fails during task execution
4. `finally` block executes:
   - Tries `pg_advisory_unlock()` - **FAILS** (connection dead)
   - Exception caught and logged
   - Lock NOT removed from `_active_locks` (line 195 never reached)
5. `_active_locks` now contains stale entry
6. Connection can't be returned to pool properly

**Impact**:
- `get_active_locks_count()` returns incorrect count
- Memory leak (stale entries accumulate)
- `cleanup_all_locks()` tries to unlock non-existent locks
- Connection pool may have invalid connections

**Recommended Fix**:
```python
finally:
    # GUARANTEED CLEANUP - Always execute regardless of exceptions
    if acquired and cursor and conn:
        try:
            cursor.execute("SELECT pg_advisory_unlock(%s)", (lock_key,))
            result = cursor.fetchone()
            unlocked = result[0] if result else False
            
            if not unlocked:
                logger.error(f"✗ Failed to release lock for '{workflow_id}'")
                
        except Exception as e:
            logger.error(f"Error releasing lock for '{workflow_id}': {e}", exc_info=True)
        finally:
            # ALWAYS remove from tracking, even if unlock failed
            with self._locks_mutex:
                self._active_locks.discard((lock_key, conn))
    
    # Return connection to pool (may mark it as bad)
    if cursor:
        try:
            cursor.close()
        except Exception as e:
            logger.debug(f"Error closing cursor: {e}")
            
    if conn:
        try:
            # Mark connection as potentially bad if we had errors
            self.connection_pool.putconn(conn)
        except Exception as e:
            logger.debug(f"Error returning connection to pool: {e}")
```

---

### 7. Active Locks Tracking Desynchronization

**Severity**: 🟡 HIGH  
**Likelihood**: MEDIUM  
**Impact**: Memory leak, incorrect monitoring

**Description**:
The `_active_locks` set can become desynchronized with actual lock state if `pg_advisory_unlock()` returns False, causing the lock to remain in tracking even though it's not actually held.

**Affected Code**:
- `framework/lock_manager.py` lines 186-200

**Code Analysis**:
```python
# Line 188-195
cursor.execute("SELECT pg_advisory_unlock(%s)", (lock_key,))
result = cursor.fetchone()
unlocked = result[0] if result else False

if unlocked:
    logger.info(f"✓ Released lock for '{workflow_id}' (key: {lock_key})")
    with self._locks_mutex:
        self._active_locks.discard((lock_key, conn))
else:
    logger.error(f"✗ Failed to release lock for '{workflow_id}' - may not have been held")
    # ❌ BUG: Lock NOT removed from _active_locks!
```

**When Does `pg_advisory_unlock()` Return False?**
- Lock was never acquired (shouldn't happen due to `if acquired` check)
- Lock was already released
- Lock was held by different connection
- Internal PostgreSQL error

**Impact**:
- `_active_locks` grows unbounded (memory leak)
- `get_active_locks_count()` returns inflated numbers
- Monitoring/metrics become inaccurate
- `cleanup_all_locks()` wastes time on non-existent locks

**Recommended Fix**:
```python
if unlocked:
    logger.info(f"✓ Released lock for '{workflow_id}' (key: {lock_key})")
else:
    logger.error(f"✗ Failed to release lock for '{workflow_id}' - may not have been held")

# ALWAYS remove from tracking regardless of unlock result
with self._locks_mutex:
    self._active_locks.discard((lock_key, conn))
```

---

## 🟠 Medium Priority Issues

### 8. Hash Collision Risk - Birthday Paradox

**Severity**: 🟠 MEDIUM  
**Likelihood**: LOW (but increases with scale)  
**Impact**: Wrong workflows blocking each other

**Description**:
The lock key generation uses only 4 bytes of SHA256 hash, then applies modulo `2^31 - 1`, resulting in approximately 2.1 billion possible lock keys. Birthday paradox suggests collision probability becomes significant after ~50,000 unique workflow IDs.

**Affected Code**:
- `framework/lock_manager.py` lines 100-104

**Code Analysis**:
```python
hash_bytes = hashlib.sha256(identifier.encode()).digest()
lock_key = int.from_bytes(hash_bytes[:4], byteorder='big', signed=False)
return lock_key % (2**31 - 1)
```

**Collision Probability**:
- Keyspace: 2,147,483,647 (2^31 - 1)
- Birthday paradox: 50% collision after ~√(2^31) ≈ 46,340 unique IDs
- At 100,000 workflow IDs: ~99.9% probability of at least one collision

**Failure Scenario**:
```python
# Two completely different workflows
workflow_a = "customer_data_pipeline_v2"
workflow_b = "financial_report_generator"

key_a = lock_manager.generate_lock_key(workflow_a)  # => 1234567890
key_b = lock_manager.generate_lock_key(workflow_b)  # => 1234567890 (collision!)

# Now they block each other even though they're unrelated!
@with_workflow_lock(lock_manager, workflow_id=workflow_a)
def process_customers():
    time.sleep(60)

@with_workflow_lock(lock_manager, workflow_id=workflow_b)
def generate_report():
    return "report"  # ❌ Blocked by unrelated workflow!
```

**Recommended Fix**:
```python
@staticmethod
def generate_lock_key(identifier: str) -> int:
    """
    Generate a 64-bit lock key from identifier.
    PostgreSQL supports bigint (64-bit) for advisory locks.
    """
    hash_bytes = hashlib.sha256(identifier.encode()).digest()
    # Use 8 bytes (64 bits) instead of 4
    lock_key = int.from_bytes(hash_bytes[:8], byteorder='big', signed=True)
    return lock_key

# Or use two 32-bit integers (PostgreSQL supports this):
@staticmethod
def generate_lock_key_pair(identifier: str) -> Tuple[int, int]:
    hash_bytes = hashlib.sha256(identifier.encode()).digest()
    key1 = int.from_bytes(hash_bytes[:4], byteorder='big', signed=False)
    key2 = int.from_bytes(hash_bytes[4:8], byteorder='big', signed=False)
    return (key1, key2)

# Then use pg_advisory_lock(key1, key2) instead
```

---

### 9. Blocking Parameter Misleading Behavior

**Severity**: 🟠 MEDIUM  
**Likelihood**: HIGH  
**Impact**: Performance issues, user confusion

**Description**:
The `blocking=False` parameter only controls SQL lock acquisition behavior, but the function can still block on connection pool operations and network I/O, leading to misleading performance characteristics.

**Affected Code**:
- `framework/lock_manager.py` lines 111, 148-165

**Misleading Scenario**:
```python
@with_workflow_lock(lock_manager, workflow_id="report", blocking=False)
def generate_report():
    return "report"

# User expectation: Returns IMMEDIATELY if lock unavailable
start = time.time()
result = generate_report()
elapsed = time.time() - start

# Actual: May take several seconds due to:
# - Getting connection from pool (can block if pool exhausted!)
# - Network latency to PostgreSQL server
# - SQL query execution time
# - Returning connection to pool

print(f"Elapsed: {elapsed}s")  # Could be 5+ seconds!
```

**What Actually Blocks**:
1. `self.connection_pool.getconn()` - Blocks if pool exhausted (no timeout)
2. Network round-trip to PostgreSQL
3. `cursor.execute()` - Network I/O
4. `cursor.fetchone()` - Network I/O
5. Returning connection to pool

**Only Non-Blocking Part**:
- `pg_try_advisory_lock()` returns immediately if lock is held

**Recommended Fix**:
```python
# Document the actual behavior clearly
def acquire_workflow_lock(
    self, 
    workflow_id: str,
    blocking: bool = True
) -> Generator[bool, None, None]:
    """
    Context manager for acquiring and releasing advisory locks.
    
    Args:
        blocking: If True, uses pg_advisory_lock() which WAITS for lock.
                  If False, uses pg_try_advisory_lock() which returns immediately.
                  
    Warning:
        Even with blocking=False, this function may block on:
        - Connection pool operations (if pool is exhausted)
        - Network I/O to PostgreSQL server
        Set appropriate timeouts on the connection string for true non-blocking behavior.
    """
    # ...
```

---

### 10. Module Import Time Initialization Failure

**Severity**: 🟠 MEDIUM  
**Likelihood**: MEDIUM  
**Impact**: Module import failure, application won't start

**Description**:
Decorators are applied at module import time. If PostgreSQL is not ready or connection fails during import, the entire module fails to load and the application cannot start.

**Affected Code**:
- `examples/decorator_usage.py` lines 35-36

**Failure Scenario**:
```python
# This runs at module import time
lock_manager = PostgresLockManager(POSTGRES_CONN)  
# ❌ Error: could not connect to server: Connection refused

# Decorators also execute at import time
@with_workflow_lock(lock_manager, workflow_id="report")
def generate_report():
    pass

# Module import fails - application won't start!
```

**Real-World Example**:
```bash
# Docker Compose startup
# App starts before PostgreSQL is ready

docker-compose up
# app_1 | Error: could not connect to PostgreSQL
# app_1 | Traceback (most recent call last):
# app_1 |   File "main.py", line 3, in <module>
# app_1 |     from workflows import generate_report
# app_1 |   File "workflows.py", line 10, in <module>
# app_1 |     lock_manager = PostgresLockManager(POSTGRES_CONN)
# app_1 | psycopg2.OperationalError: could not connect to server
# app_1 exited with code 1
```

**Recommended Fix**:
```python
# Option A: Lazy initialization
_lock_manager = None

def get_lock_manager():
    global _lock_manager
    if _lock_manager is None:
        _lock_manager = PostgresLockManager(POSTGRES_CONN)
    return _lock_manager

@with_workflow_lock(get_lock_manager, workflow_id="report")
def generate_report():
    pass

# Option B: Retry logic in initialization
def create_lock_manager_with_retry(max_attempts=5, delay=2):
    for attempt in range(max_attempts):
        try:
            return PostgresLockManager(POSTGRES_CONN)
        except Exception as e:
            if attempt == max_attempts - 1:
                raise
            logger.warning(f"Failed to connect (attempt {attempt+1}/{max_attempts}): {e}")
            time.sleep(delay)
            
lock_manager = create_lock_manager_with_retry()

# Option C: Application factory pattern
def create_app(config):
    app = Flask(__name__)
    
    # Initialize lock manager after app is configured
    app.lock_manager = PostgresLockManager(config['POSTGRES_CONN'])
    
    # Apply decorators lazily
    @app.route('/report')
    def generate_report():
        with app.lock_manager.acquire_workflow_lock("report") as acquired:
            # ...
```

---

### 11. Multiple Signal Handlers Conflict

**Severity**: 🟠 MEDIUM  
**Likelihood**: MEDIUM (in multi-module applications)  
**Impact**: Only last handler executes, incomplete cleanup

**Description**:
When multiple `PostgresLockManager` instances are created with `auto_cleanup_on_signals=True`, each one registers signal handlers that overwrite the previous ones. Only the last handler will execute on shutdown.

**Affected Code**:
- `framework/lock_manager.py` lines 71-84

**Failure Scenario**:
```python
# module_a.py
lock_manager_a = PostgresLockManager(POSTGRES_CONN)  # Registers SIGINT handler

# module_b.py  
lock_manager_b = PostgresLockManager(POSTGRES_CONN)  # Overwrites SIGINT handler!

# User presses Ctrl+C
# Only lock_manager_b's cleanup executes
# lock_manager_a's locks are NOT cleaned up
```

**Code Analysis**:
```python
def _setup_signal_handlers(self):
    def cleanup_handler(signum, frame):
        self.cleanup_all_locks()  # Only cleans up THIS manager's locks
        sys.exit(0)
    
    signal.signal(signal.SIGTERM, cleanup_handler)  # Overwrites previous handler!
    signal.signal(signal.SIGINT, cleanup_handler)   # Overwrites previous handler!
```

**Impact**:
- First lock manager's locks never cleaned up
- Resources leaked
- Shutdown incomplete

**Recommended Fix**:
```python
# Option A: Global registry of lock managers
_global_lock_managers = []
_signal_handlers_registered = False

class PostgresLockManager:
    def __init__(self, ...):
        global _signal_handlers_registered
        
        # Register this manager globally
        _global_lock_managers.append(self)
        
        # Register signal handlers only once
        if auto_cleanup_on_signals and not _signal_handlers_registered:
            self._setup_global_signal_handlers()
            _signal_handlers_registered = True
            
    @staticmethod
    def _setup_global_signal_handlers():
        def cleanup_handler(signum, frame):
            logger.warning(f"Received signal {signum}, cleaning up ALL lock managers...")
            for manager in _global_lock_managers:
                try:
                    manager.cleanup_all_locks()
                except Exception as e:
                    logger.error(f"Error cleaning up manager: {e}")
            sys.exit(0)
        
        signal.signal(signal.SIGTERM, cleanup_handler)
        signal.signal(signal.SIGINT, cleanup_handler)

# Option B: Chain handlers
def _setup_signal_handlers(self):
    # Save existing handler
    old_sigterm = signal.signal(signal.SIGTERM, signal.SIG_DFL)
    old_sigint = signal.signal(signal.SIGINT, signal.SIG_DFL)
    
    def cleanup_handler(signum, frame):
        self.cleanup_all_locks()
        # Call previous handler if it exists
        if old_sigterm and old_sigterm != signal.SIG_DFL:
            old_sigterm(signum, frame)
        sys.exit(0)
```

---

## 🔵 Low Priority Issues

### 12. Timeout Parameter Not Implemented

**Severity**: 🔵 LOW  
**Likelihood**: N/A  
**Impact**: Feature incomplete

**Description**:
The `timeout_seconds` parameter is documented but not actually implemented. It currently just uses `pg_try_advisory_lock()` which doesn't support timeout.

**Affected Code**:
- `framework/lock_manager.py` lines 110, 149-154

**Code**:
```python
def acquire_workflow_lock(
    self, 
    workflow_id: str, 
    timeout_seconds: Optional[int] = None,  # Documented but unused!
    blocking: bool = True
):
    # ...
    if blocking:
        if timeout_seconds:
            # Try with timeout (using try_lock in a loop)
            logger.debug(f"Attempting to acquire lock with timeout {timeout_seconds}s")
            cursor.execute("SELECT pg_try_advisory_lock(%s)", (lock_key,))
            # ❌ BUG: This doesn't actually implement timeout - just tries once!
```

**Recommended Fix**:
```python
if timeout_seconds:
    # Implement actual timeout with retry loop
    start_time = time.time()
    retry_interval = 0.1  # 100ms
    
    while True:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", (lock_key,))
        result = cursor.fetchone()
        acquired = result[0] if result else False
        
        if acquired:
            break
            
        elapsed = time.time() - start_time
        if elapsed >= timeout_seconds:
            logger.debug(f"Lock acquisition timeout after {elapsed:.2f}s")
            acquired = False
            break
            
        time.sleep(retry_interval)
```

---

### 13. No Lock Metrics or Observability

**Severity**: 🔵 LOW  
**Likelihood**: N/A  
**Impact**: Difficult to debug production issues

**Description**:
The framework lacks metrics for monitoring lock behavior in production: lock wait times, contention rates, acquisition failures, etc.

**Recommended Enhancement**:
```python
class PostgresLockManager:
    def __init__(self, ...):
        self._metrics = {
            'locks_acquired': 0,
            'locks_failed': 0,
            'lock_wait_time_total': 0.0,
            'lock_hold_times': []
        }
        
    def acquire_workflow_lock(self, ...):
        start_time = time.time()
        # ... lock acquisition ...
        
        if acquired:
            self._metrics['locks_acquired'] += 1
            wait_time = time.time() - start_time
            self._metrics['lock_wait_time_total'] += wait_time
        else:
            self._metrics['locks_failed'] += 1
            
    def get_metrics(self) -> dict:
        return self._metrics.copy()
```

---

### 14. No Support for Lock Priority or Queuing

**Severity**: 🔵 LOW  
**Likelihood**: N/A  
**Impact**: Cannot prioritize critical workflows

**Description**:
All workflows have equal priority when competing for locks. No way to prioritize critical workflows over background tasks.

**Recommended Enhancement**:
```python
def acquire_workflow_lock(
    self,
    workflow_id: str,
    priority: int = 0,  # Higher = more important
    **kwargs
):
    # Could implement priority queue for lock waiters
    # High priority workflows get lock first when it's released
```

---

## 📊 Risk Summary Matrix

| Issue | Severity | Likelihood | Impact | Priority |
|-------|----------|-----------|--------|----------|
| 1. Stale lock manager reference | 🔴 Critical | High | Complete failure | P0 |
| 2. Connection pool exhaustion | 🔴 Critical | Medium | App hang | P0 |
| 3. Return type inconsistency | 🔴 Critical | High | Type errors | P0 |
| 4. Recursive deadlock | 🟡 High | Low | Deadlock | P1 |
| 5. Signal handler interruption | 🟡 High | Medium | Data corruption | P1 |
| 6. Connection failure during lock | 🟡 High | Medium | Orphaned locks | P1 |
| 7. Active locks desync | 🟡 High | Medium | Memory leak | P1 |
| 8. Hash collision | 🟠 Medium | Low | Wrong locks | P2 |
| 9. Blocking parameter confusion | 🟠 Medium | High | Performance | P2 |
| 10. Import time failure | 🟠 Medium | Medium | Won't start | P2 |
| 11. Signal handler conflict | 🟠 Medium | Medium | Incomplete cleanup | P2 |
| 12. Timeout not implemented | 🔵 Low | N/A | Feature gap | P3 |
| 13. No metrics | 🔵 Low | N/A | Hard to debug | P3 |
| 14. No priority queuing | 🔵 Low | N/A | No prioritization | P3 |

---

## 🔧 Recommended Actions

### Immediate (P0 - Must Fix)

1. **Fix stale lock manager reference** - Implement lazy initialization or health checks
2. **Add connection pool timeout** - Prevent indefinite blocking
3. **Fix return type inconsistency** - Always raise exception or return Optional

### Short Term (P1 - Should Fix)

4. **Add deadlock detection** - Track locks per thread/connection
5. **Implement graceful shutdown** - Grace period before sys.exit()
6. **Fix active locks tracking** - Always remove from tracking, even on unlock failure
7. **Add nested finally block** - Guarantee tracking cleanup

### Medium Term (P2 - Nice to Have)

8. **Use 64-bit lock keys** - Reduce collision probability
9. **Document blocking behavior** - Clarify what actually blocks
10. **Add retry logic** - Handle temporary connection failures
11. **Global signal handler registry** - Support multiple lock managers

### Long Term (P3 - Future Enhancements)

12. **Implement timeout properly** - Retry loop with actual timeout
13. **Add metrics/observability** - Monitor lock behavior
14. **Priority queue support** - Allow workflow prioritization

---

## 📝 Testing Recommendations

Each issue should have corresponding tests:

```python
# Test 1: Stale lock manager
def test_closed_lock_manager():
    lock_mgr = PostgresLockManager(conn)
    
    @with_workflow_lock(lock_mgr)
    def func():
        return "ok"
    
    lock_mgr.close()
    
    with pytest.raises(PoolError):
        func()  # Should fail gracefully

# Test 2: Pool exhaustion
def test_pool_exhaustion():
    lock_mgr = PostgresLockManager(conn, max_conn=2)
    # Launch 3 concurrent attempts
    # Verify timeout behavior

# Test 3: Return type consistency
def test_return_type():
    @with_workflow_lock(lock_mgr)
    def func() -> str:
        return "result"
    
    result = func()
    assert isinstance(result, (str, dict))  # Current behavior
    # Should be: assert isinstance(result, str)  # After fix
```

---

## 🤝 Contributing

If you'd like to help fix these issues:

1. Pick an issue from the table above
2. Create a branch: `fix/issue-{number}-{description}`
3. Add tests that reproduce the issue
4. Implement the fix
5. Verify all tests pass
6. Submit a pull request

---

**Document Version**: 1.0  
**Last Updated**: 2025-11-11  
**Status**: 🔍 Review Required - Awaiting Fixes

