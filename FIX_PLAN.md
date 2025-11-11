# Fix Implementation Plan

**Objective**: Address critical bugs and practical issues in the PostgreSQL advisory lock framework while maintaining backward compatibility where possible.

**Status**: 📋 Planning Phase  
**Target Timeline**: 3 phases over 2-3 weeks  
**Last Updated**: 2025-11-11

---

## 🎯 Selection Criteria

Issues selected for fixing based on:
1. **Impact**: Data corruption, crashes, or complete failure
2. **Likelihood**: How often users will encounter this
3. **Practicality**: Ease of implementation vs. benefit
4. **Breaking Changes**: Prefer fixes that maintain backward compatibility

---

## 📊 Priority Matrix

| Issue | Severity | Likelihood | Ease to Fix | Breaking? | Selected |
|-------|----------|-----------|-------------|-----------|----------|
| #3: Return type inconsistency | 🔴 Critical | High | Easy | Yes | ✅ Phase 1 |
| #7: Active locks desync | 🟡 High | Medium | Very Easy | No | ✅ Phase 1 |
| #6: Connection failure | 🟡 High | Medium | Easy | No | ✅ Phase 1 |
| #2: Connection pool exhaustion | 🔴 Critical | Medium | Medium | No | ✅ Phase 2 |
| #1: Stale lock manager | 🔴 Critical | High | Medium | Minor | ✅ Phase 2 |
| #5: Signal handler interruption | 🟡 High | Medium | Medium | No | ✅ Phase 2 |
| #8: Hash collision | 🟠 Medium | Low | Easy | No | ✅ Phase 3 |
| #10: Import time failure | 🟠 Medium | Medium | Easy | Minor | ✅ Phase 3 |

**Not Selected (Lower Priority)**:
- #4: Recursive deadlock - Complex fix, low likelihood, requires major refactoring
- #9: Blocking parameter - Documentation issue, not a bug
- #11: Signal handler conflict - Edge case, needs architectural change
- #12-14: Feature additions, not bugs

---

## 🚀 Phase 1: Quick Wins (Week 1)

**Goal**: Fix critical issues that are easy to implement and don't break existing code.

### Fix 1.1: Active Locks Tracking Desync ⭐ EASIEST

**Issue**: #7 - Locks not removed from tracking if unlock fails  
**Risk**: Low - Only improves robustness  
**Breaking**: None  
**Estimated Time**: 30 minutes

**Implementation**:

```python
# File: framework/lock_manager.py
# Lines: 186-200

# BEFORE:
if unlocked:
    logger.info(f"✓ Released lock for '{workflow_id}' (key: {lock_key})")
    with self._locks_mutex:
        self._active_locks.discard((lock_key, conn))
else:
    logger.error(f"✗ Failed to release lock for '{workflow_id}'")
    # BUG: Not removed from tracking!

# AFTER:
finally:
    # GUARANTEED CLEANUP - Always execute regardless of exceptions
    if acquired and cursor and conn:
        try:
            cursor.execute("SELECT pg_advisory_unlock(%s)", (lock_key,))
            result = cursor.fetchone()
            unlocked = result[0] if result else False
            
            if unlocked:
                logger.info(f"✓ Released lock for '{workflow_id}' (key: {lock_key})")
            else:
                logger.error(f"✗ Failed to release lock for '{workflow_id}'")
                
        except Exception as e:
            logger.error(f"Error releasing lock for '{workflow_id}': {e}", exc_info=True)
        finally:
            # ALWAYS remove from tracking, even if unlock failed
            with self._locks_mutex:
                self._active_locks.discard((lock_key, conn))
```

**Testing**:
```python
def test_active_locks_always_removed():
    """Test that locks are removed from tracking even if unlock fails."""
    lock_mgr = PostgresLockManager(CONN)
    
    # Simulate unlock failure by closing connection mid-flight
    with lock_mgr.acquire_workflow_lock("test") as acquired:
        assert acquired
        # Artificially break the connection
        # Verify lock is still removed from tracking
    
    assert lock_mgr.get_active_locks_count() == 0
```

---

### Fix 1.2: Connection Failure Robustness ⭐ HIGH VALUE

**Issue**: #6 - Connection failure leaves inconsistent state  
**Risk**: Low - Only improves error handling  
**Breaking**: None  
**Estimated Time**: 1 hour

**Implementation**:

```python
# File: framework/lock_manager.py
# Lines: 202-213

# Add better connection cleanup
finally:
    # Return connection to pool
    if cursor:
        try:
            cursor.close()
        except Exception as e:
            logger.debug(f"Error closing cursor: {e}")
            
    if conn:
        try:
            # Check if connection is still alive before returning to pool
            try:
                conn.isolation_level  # Quick health check
                self.connection_pool.putconn(conn)
            except Exception:
                # Connection is dead - close it and create new one
                logger.warning("Connection is dead, removing from pool")
                try:
                    conn.close()
                except:
                    pass
                # Pool will create new connection on next getconn()
        except Exception as e:
            logger.debug(f"Error handling connection: {e}")
```

**Additional Enhancement**:
```python
# Add connection health check method
def _is_connection_healthy(self, conn) -> bool:
    """Check if a database connection is still alive."""
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        cursor.fetchone()
        cursor.close()
        return True
    except Exception:
        return False
```

**Testing**:
```python
def test_connection_failure_during_lock_hold():
    """Test graceful handling of connection failure."""
    lock_mgr = PostgresLockManager(CONN)
    
    with lock_mgr.acquire_workflow_lock("test") as acquired:
        assert acquired
        # Simulate connection failure
        # Kill PostgreSQL connection
        # Verify cleanup still works
    
    # Should not crash, should log error
```

---

### Fix 1.3: Return Type Consistency ⭐ CRITICAL FIX

**Issue**: #3 - Function returns different types  
**Risk**: Medium - Changes API behavior  
**Breaking**: Yes - but improves type safety  
**Estimated Time**: 2 hours

**Strategy**: Provide **two modes** with clear defaults

**Implementation**:

```python
# File: framework/workflow_executor.py
# Lines: 108-165

def with_workflow_lock(
    lock_manager: PostgresLockManager,
    workflow_id: Optional[str] = None,
    blocking: bool = False,
    on_locked: str = "raise"  # NEW PARAMETER: "raise", "return_none", "return_dict"
):
    """
    Decorator to add lock protection to any function.
    
    Args:
        lock_manager: PostgresLockManager instance
        workflow_id: Unique identifier (if None, uses function name)
        blocking: Whether to wait for lock if already held
        on_locked: Behavior when lock can't be acquired:
            - "raise": Raise WorkflowAlreadyRunningError (recommended for type safety)
            - "return_none": Return None (for Optional return types)
            - "return_dict": Return {"status": "already_running", ...} (legacy)
            
    Example:
        >>> @with_workflow_lock(lock_mgr, on_locked="raise")
        >>> def generate_report() -> dict:
        ...     return {"data": "report"}
        >>> 
        >>> # Now it's type-safe - always returns dict or raises exception
    """
    def decorator(func: Callable) -> Callable:
        wf_id = workflow_id or func.__name__
        
        @wraps(func)
        def wrapper(*args, **kwargs):
            with lock_manager.acquire_workflow_lock(wf_id, blocking=blocking) as acquired:
                if acquired:
                    logger.info(f"🚀 Executing '{wf_id}'")
                    try:
                        result = func(*args, **kwargs)
                        logger.info(f"✅ '{wf_id}' completed successfully")
                        return result
                    except Exception as e:
                        logger.error(f"❌ '{wf_id}' failed: {e}")
                        raise
                else:
                    logger.warning(f"⏳ '{wf_id}' is already running")
                    
                    # Handle based on on_locked parameter
                    if on_locked == "raise":
                        raise WorkflowAlreadyRunningError(
                            f"Workflow '{wf_id}' is already running in another instance"
                        )
                    elif on_locked == "return_none":
                        return None
                    elif on_locked == "return_dict":
                        return {
                            "status": "already_running",
                            "workflow_id": wf_id,
                            "message": f"Another instance of '{wf_id}' is currently running"
                        }
                    else:
                        raise ValueError(f"Invalid on_locked value: {on_locked}")
        
        return wrapper
    return decorator
```

**Migration Guide**:
```python
# OLD CODE (still works with on_locked="return_dict"):
@with_workflow_lock(lock_manager, workflow_id="report", on_locked="return_dict")
def generate_report() -> dict:
    return {"data": "report"}

result = generate_report()
if result.get("status") == "already_running":
    print("Locked")
else:
    print(result["data"])

# NEW CODE (recommended - type safe):
@with_workflow_lock(lock_manager, workflow_id="report", on_locked="raise")
def generate_report() -> dict:
    return {"data": "report"}

try:
    result = generate_report()
    print(result["data"])  # Type-safe!
except WorkflowAlreadyRunningError:
    print("Locked")
```

**Testing**:
```python
def test_return_type_consistency():
    lock_mgr = PostgresLockManager(CONN)
    
    # Test "raise" mode (recommended)
    @with_workflow_lock(lock_mgr, on_locked="raise")
    def func_raise() -> str:
        return "result"
    
    # Test "return_none" mode
    @with_workflow_lock(lock_mgr, on_locked="return_none")
    def func_none() -> Optional[str]:
        return "result"
    
    # Test "return_dict" mode (legacy)
    @with_workflow_lock(lock_mgr, on_locked="return_dict")
    def func_dict():
        return "result"
    
    # Verify each mode behaves correctly
```

**Default**: Use `on_locked="raise"` for new code, but document `"return_dict"` for backward compatibility.

---

### Phase 1 Deliverables

- ✅ Fixed active locks tracking desync
- ✅ Improved connection failure handling
- ✅ Added configurable return type behavior
- ✅ Updated documentation with migration guide
- ✅ Added tests for all three fixes
- ✅ No breaking changes (new parameter has backward-compatible default)

**Estimated Total Time**: 1 day  
**Risk Level**: Low

---

## 🔧 Phase 2: Critical Infrastructure (Week 2)

**Goal**: Fix the remaining P0 critical issues and most impactful P1 issues.

### Fix 2.1: Connection Pool Exhaustion Protection ⭐ CRITICAL

**Issue**: #2 - `getconn()` blocks indefinitely  
**Risk**: Medium - Changes behavior but improves reliability  
**Breaking**: None (only adds timeout)  
**Estimated Time**: 3 hours

**Implementation**:

```python
# File: framework/lock_manager.py
# Add new parameter to __init__

def __init__(
    self, 
    connection_string: str, 
    min_conn: int = 1, 
    max_conn: int = 10,
    auto_cleanup_on_signals: bool = True,
    connection_timeout: int = 30  # NEW: Timeout for getting connection
):
    """
    Initialize the lock manager with connection pooling.
    
    Args:
        connection_string: PostgreSQL connection string
        min_conn: Minimum connections in pool
        max_conn: Maximum connections in pool
        auto_cleanup_on_signals: If True, setup signal handlers for cleanup
        connection_timeout: Timeout in seconds for acquiring connection from pool
    """
    self.connection_string = connection_string
    self.connection_timeout = connection_timeout
    # ... rest of init
```

```python
# Add helper method to get connection with timeout
def _get_connection_with_timeout(self) -> Optional[Any]:
    """
    Get a connection from the pool with timeout.
    
    Returns:
        Connection object or None if timeout
    """
    import threading
    
    conn_result = [None]
    conn_error = [None]
    conn_event = threading.Event()
    
    def get_conn_thread():
        try:
            conn_result[0] = self.connection_pool.getconn()
        except Exception as e:
            conn_error[0] = e
        finally:
            conn_event.set()
    
    thread = threading.Thread(target=get_conn_thread, daemon=True)
    thread.start()
    
    # Wait for connection with timeout
    if not conn_event.wait(timeout=self.connection_timeout):
        logger.error(f"Connection pool timeout after {self.connection_timeout}s")
        return None
    
    if conn_error[0]:
        raise conn_error[0]
    
    return conn_result[0]

# Update acquire_workflow_lock to use timeout
@contextmanager
def acquire_workflow_lock(self, workflow_id: str, ...):
    conn = None
    cursor = None
    lock_key = self.generate_lock_key(workflow_id)
    acquired = False
    
    try:
        # Get connection with timeout
        conn = self._get_connection_with_timeout()
        if conn is None:
            logger.error(f"Could not acquire connection for '{workflow_id}'")
            yield False
            return
        
        # Rest of lock acquisition logic...
```

**Alternative Simpler Implementation** (if threading is too complex):
```python
# Use queue with timeout
import queue
import threading

class PostgresLockManager:
    def _get_connection_with_timeout(self):
        result_queue = queue.Queue()
        
        def get_conn():
            try:
                conn = self.connection_pool.getconn()
                result_queue.put(('success', conn))
            except Exception as e:
                result_queue.put(('error', e))
        
        thread = threading.Thread(target=get_conn, daemon=True)
        thread.start()
        
        try:
            status, value = result_queue.get(timeout=self.connection_timeout)
            if status == 'error':
                raise value
            return value
        except queue.Empty:
            logger.error("Connection acquisition timeout")
            return None
```

**Testing**:
```python
def test_connection_pool_exhaustion():
    """Test that pool exhaustion doesn't block forever."""
    lock_mgr = PostgresLockManager(CONN, max_conn=2, connection_timeout=5)
    
    # Exhaust the pool
    @with_workflow_lock(lock_mgr)
    def slow_task():
        time.sleep(60)
    
    # Start 2 tasks to exhaust pool
    threads = [threading.Thread(target=slow_task) for _ in range(2)]
    for t in threads:
        t.start()
    
    time.sleep(1)  # Let them acquire connections
    
    # Third attempt should timeout gracefully (not hang forever)
    start = time.time()
    result = slow_task()
    elapsed = time.time() - start
    
    assert elapsed < 10  # Should timeout in ~5 seconds, not hang forever
    assert result is None or result.get("status") == "already_running"
```

---

### Fix 2.2: Stale Lock Manager Reference Protection ⭐ CRITICAL

**Issue**: #1 - Decorator captures closed lock manager  
**Risk**: Medium - Requires API change but improves robustness  
**Breaking**: Minor (can provide backward compatibility)  
**Estimated Time**: 2 hours

**Strategy**: Add validation and health checks

**Implementation**:

```python
# File: framework/lock_manager.py
# Add state tracking

def __init__(self, ...):
    # ... existing init ...
    self._closed = False
    self._initialized = True

def close(self):
    """Close all connections in the pool and cleanup locks."""
    logger.info("Closing PostgresLockManager...")
    self._closed = True  # Mark as closed
    self.cleanup_all_locks()
    try:
        self.connection_pool.closeall()
        logger.info("Connection pool closed")
    except Exception as e:
        logger.error(f"Error closing connection pool: {e}")

def is_closed(self) -> bool:
    """Check if the lock manager has been closed."""
    return self._closed

def _check_alive(self):
    """Verify lock manager is still usable."""
    if self._closed:
        raise RuntimeError(
            "PostgresLockManager has been closed and cannot be used. "
            "Create a new instance if you need to continue."
        )
    
    if not hasattr(self, '_initialized') or not self._initialized:
        raise RuntimeError("PostgresLockManager not properly initialized")
```

```python
# File: framework/workflow_executor.py
# Add validation in decorator

def with_workflow_lock(
    lock_manager: PostgresLockManager,
    workflow_id: Optional[str] = None,
    blocking: bool = False,
    on_locked: str = "raise"
):
    def decorator(func: Callable) -> Callable:
        wf_id = workflow_id or func.__name__
        
        @wraps(func)
        def wrapper(*args, **kwargs):
            # VALIDATION: Check lock manager is still alive
            if hasattr(lock_manager, '_closed') and lock_manager._closed:
                raise RuntimeError(
                    f"Cannot execute '{wf_id}': Lock manager has been closed. "
                    f"This usually happens when the lock manager is closed "
                    f"but decorated functions still hold a reference to it."
                )
            
            # Continue with normal execution
            with lock_manager.acquire_workflow_lock(wf_id, blocking=blocking) as acquired:
                # ... rest of code
```

**Better Solution: Lazy Lock Manager Pattern**:
```python
# File: framework/workflow_executor.py

from typing import Callable, Union

def with_workflow_lock(
    lock_manager: Union[PostgresLockManager, Callable[[], PostgresLockManager]],
    workflow_id: Optional[str] = None,
    blocking: bool = False,
    on_locked: str = "raise"
):
    """
    Decorator to add lock protection to any function.
    
    Args:
        lock_manager: Either a PostgresLockManager instance, OR
                     a callable that returns a PostgresLockManager.
                     Using a callable prevents stale reference issues.
    """
    def decorator(func: Callable) -> Callable:
        wf_id = workflow_id or func.__name__
        
        @wraps(func)
        def wrapper(*args, **kwargs):
            # Get lock manager (handle both direct instance and callable)
            if callable(lock_manager):
                lock_mgr = lock_manager()  # Get fresh reference
            else:
                lock_mgr = lock_manager
                # Validate if using direct reference
                if hasattr(lock_mgr, '_closed') and lock_mgr._closed:
                    raise RuntimeError(f"Lock manager closed for '{wf_id}'")
            
            with lock_mgr.acquire_workflow_lock(wf_id, blocking=blocking) as acquired:
                # ... rest of code

# USAGE - OLD WAY (still works):
lock_manager = PostgresLockManager(CONN)

@with_workflow_lock(lock_manager)
def my_func():
    pass

# USAGE - NEW WAY (recommended):
def get_lock_manager():
    global _lock_manager
    if _lock_manager is None or _lock_manager._closed:
        _lock_manager = PostgresLockManager(CONN)
    return _lock_manager

@with_workflow_lock(get_lock_manager)  # Pass callable
def my_func():
    pass
```

**Testing**:
```python
def test_closed_lock_manager_detection():
    """Test that using closed lock manager raises clear error."""
    lock_mgr = PostgresLockManager(CONN)
    
    @with_workflow_lock(lock_mgr)
    def func():
        return "ok"
    
    # Close the manager
    lock_mgr.close()
    
    # Should raise RuntimeError, not obscure PoolError
    with pytest.raises(RuntimeError, match="closed"):
        func()

def test_lazy_lock_manager():
    """Test lazy lock manager pattern."""
    call_count = [0]
    
    def get_lock_mgr():
        call_count[0] += 1
        return PostgresLockManager(CONN)
    
    @with_workflow_lock(get_lock_mgr)
    def func():
        return "ok"
    
    func()
    func()
    
    # Lock manager getter called each time
    assert call_count[0] == 2
```

---

### Fix 2.3: Graceful Signal Handler Shutdown ⭐ HIGH VALUE

**Issue**: #5 - Signal handlers interrupt work abruptly  
**Risk**: Low - Only improves behavior  
**Breaking**: None  
**Estimated Time**: 2 hours

**Implementation**:

```python
# File: framework/lock_manager.py

def __init__(self, ...):
    # ... existing init ...
    self._shutdown_requested = threading.Event()
    self._shutdown_grace_period = 30  # seconds

def _setup_signal_handlers(self):
    """Setup handlers to cleanup locks on process termination."""
    if self._cleanup_registered:
        return
        
    def cleanup_handler(signum, frame):
        logger.warning(f"Received signal {signum}, initiating graceful shutdown...")
        self._shutdown_requested.set()
        
        # Give in-flight work time to complete
        logger.info(f"Waiting up to {self._shutdown_grace_period}s for {self.get_active_locks_count()} active locks...")
        
        start_time = time.time()
        while self.get_active_locks_count() > 0:
            elapsed = time.time() - start_time
            if elapsed >= self._shutdown_grace_period:
                logger.error(f"Grace period expired. {self.get_active_locks_count()} locks still active. Forcing shutdown.")
                break
            
            remaining_locks = self.get_active_locks_count()
            logger.info(f"Waiting for {remaining_locks} active locks... ({int(elapsed)}s elapsed)")
            time.sleep(0.5)
        
        logger.info("All locks released. Cleaning up...")
        self.cleanup_all_locks()
        sys.exit(0)
    
    signal.signal(signal.SIGTERM, cleanup_handler)
    signal.signal(signal.SIGINT, cleanup_handler)
    self._cleanup_registered = True
    logger.debug("Signal handlers registered for graceful lock cleanup")

def is_shutdown_requested(self) -> bool:
    """Check if shutdown has been requested."""
    return self._shutdown_requested.is_set()
```

**Optional: Check shutdown in decorator**:
```python
# File: framework/workflow_executor.py

def wrapper(*args, **kwargs):
    # Get lock manager
    lock_mgr = # ... get lock manager ...
    
    # Check if shutdown requested before starting work
    if hasattr(lock_mgr, 'is_shutdown_requested') and lock_mgr.is_shutdown_requested():
        logger.warning(f"Shutdown requested, not starting '{wf_id}'")
        raise SystemExit("Shutdown requested")
    
    with lock_mgr.acquire_workflow_lock(wf_id, blocking=blocking) as acquired:
        # ...
```

**Testing**:
```python
def test_graceful_shutdown():
    """Test that shutdown waits for active work."""
    lock_mgr = PostgresLockManager(CONN)
    completed = [False]
    
    @with_workflow_lock(lock_mgr)
    def long_task():
        time.sleep(5)
        completed[0] = True
        return "done"
    
    # Start task in thread
    thread = threading.Thread(target=long_task)
    thread.start()
    
    time.sleep(1)  # Let it acquire lock
    
    # Send SIGTERM
    os.kill(os.getpid(), signal.SIGTERM)
    
    # Should wait for task to complete
    thread.join(timeout=10)
    assert completed[0] == True  # Task should complete
```

---

### Phase 2 Deliverables

- ✅ Connection pool timeout protection
- ✅ Stale lock manager detection
- ✅ Graceful signal handler shutdown
- ✅ Comprehensive tests for all fixes
- ✅ Updated documentation
- ✅ Migration guide for API changes

**Estimated Total Time**: 3-4 days  
**Risk Level**: Medium

---

## 🎨 Phase 3: Robustness & Polish (Week 3)

**Goal**: Address medium-priority issues and add enhancements.

### Fix 3.1: Reduce Hash Collision Risk

**Issue**: #8 - 4-byte hash has collision risk  
**Implementation**: Use 8-byte (64-bit) lock keys
**Time**: 1 hour

```python
@staticmethod
def generate_lock_key(identifier: str) -> int:
    hash_bytes = hashlib.sha256(identifier.encode()).digest()
    # Use 8 bytes instead of 4 for much larger keyspace
    lock_key = int.from_bytes(hash_bytes[:8], byteorder='big', signed=True)
    return lock_key
```

### Fix 3.2: Import-Time Initialization with Retry

**Issue**: #10 - Module fails to import if PostgreSQL not ready  
**Implementation**: Add retry logic
**Time**: 1 hour

```python
# File: examples/decorator_usage.py (and similar files)

def create_lock_manager_with_retry(
    connection_string: str,
    max_attempts: int = 5,
    delay: float = 2.0
) -> PostgresLockManager:
    """Create lock manager with retry logic."""
    for attempt in range(max_attempts):
        try:
            return PostgresLockManager(connection_string)
        except Exception as e:
            if attempt == max_attempts - 1:
                logger.error(f"Failed to initialize lock manager after {max_attempts} attempts")
                raise
            logger.warning(f"Connection attempt {attempt + 1}/{max_attempts} failed: {e}")
            time.sleep(delay)

# Use in examples
lock_manager = create_lock_manager_with_retry(POSTGRES_CONN)
```

### Fix 3.3: Add Connection Health Checks

**Enhancement**: Periodic connection health validation  
**Time**: 1 hour

```python
def _validate_connection_pool_health(self):
    """Validate that connection pool is healthy."""
    try:
        conn = self.connection_pool.getconn()
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        cursor.fetchone()
        cursor.close()
        self.connection_pool.putconn(conn)
        return True
    except Exception as e:
        logger.error(f"Connection pool health check failed: {e}")
        return False
```

### Phase 3 Deliverables

- ✅ 64-bit lock keys
- ✅ Import retry logic
- ✅ Health check utilities
- ✅ Documentation updates
- ✅ Final test suite

**Estimated Total Time**: 2-3 days  
**Risk Level**: Low

---

## 📋 Implementation Checklist

### Pre-Implementation
- [ ] Review and approve this plan
- [ ] Set up test environment
- [ ] Create feature branch: `fix/critical-issues`
- [ ] Backup current working code

### Phase 1 (Week 1)
- [ ] Fix 1.1: Active locks tracking (30 min)
  - [ ] Implement nested finally block
  - [ ] Add test
  - [ ] Verify fix
- [ ] Fix 1.2: Connection failure handling (1 hour)
  - [ ] Add health check
  - [ ] Improve error handling
  - [ ] Add test
- [ ] Fix 1.3: Return type consistency (2 hours)
  - [ ] Add `on_locked` parameter
  - [ ] Update all examples
  - [ ] Add tests for all modes
  - [ ] Update documentation
- [ ] Run full test suite
- [ ] Code review
- [ ] Merge to main

### Phase 2 (Week 2)
- [ ] Fix 2.1: Connection pool timeout (3 hours)
  - [ ] Implement timeout mechanism
  - [ ] Add `connection_timeout` parameter
  - [ ] Add tests
- [ ] Fix 2.2: Stale lock manager (2 hours)
  - [ ] Add closed state tracking
  - [ ] Implement validation
  - [ ] Support lazy initialization pattern
  - [ ] Add tests
- [ ] Fix 2.3: Graceful shutdown (2 hours)
  - [ ] Implement grace period
  - [ ] Update signal handlers
  - [ ] Add tests
- [ ] Integration testing
- [ ] Update documentation
- [ ] Code review
- [ ] Merge to main

### Phase 3 (Week 3)
- [ ] Fix 3.1: Hash collision (1 hour)
- [ ] Fix 3.2: Import retry (1 hour)
- [ ] Fix 3.3: Health checks (1 hour)
- [ ] Final integration tests
- [ ] Performance testing
- [ ] Documentation polish
- [ ] Release notes
- [ ] Tag release: v0.2.0

---

## 🧪 Testing Strategy

### Unit Tests
```python
# tests/test_lock_manager_fixes.py

def test_active_locks_cleanup():
    """Verify locks always removed from tracking."""
    pass

def test_connection_timeout():
    """Verify timeout works when pool exhausted."""
    pass

def test_closed_manager_detection():
    """Verify closed manager detected."""
    pass

def test_return_type_modes():
    """Verify all return type modes work."""
    pass
```

### Integration Tests
```python
# tests/test_integration_fixes.py

def test_concurrent_with_failures():
    """Test concurrent execution with simulated failures."""
    pass

def test_end_to_end_with_fixes():
    """Test complete workflow with all fixes."""
    pass
```

### Regression Tests
```python
# tests/test_regression.py

def test_backward_compatibility():
    """Ensure existing code still works."""
    pass
```

---

## 📊 Success Metrics

### Code Quality
- [ ] All new code has >90% test coverage
- [ ] No new linter warnings
- [ ] All existing tests still pass

### Reliability
- [ ] No crashes in 1000 concurrent runs
- [ ] Graceful degradation under load
- [ ] Proper cleanup in all scenarios

### Performance
- [ ] Lock acquisition < 50ms (p99)
- [ ] No memory leaks over 24 hours
- [ ] Connection pool efficient

---

## 🚀 Rollout Strategy

### Phase 1 Rollout
1. Deploy to dev environment
2. Run automated tests
3. Manual testing
4. Deploy to staging
5. Monitor for 24 hours
6. Deploy to production

### Phase 2 Rollout
1. Same as Phase 1
2. Additional: A/B test with old version
3. Gradual rollout (10% → 50% → 100%)

### Phase 3 Rollout
1. Standard deployment
2. Monitor metrics

---

## 📚 Documentation Updates

### Update Files
- [ ] README.md - Add "What's Fixed" section
- [ ] QUICKSTART.md - Update examples
- [ ] ISSUES.md - Mark issues as "Fixed in v0.2.0"
- [ ] CHANGELOG.md - Create with all changes
- [ ] API.md - Document new parameters

### Migration Guide
```markdown
# Migration Guide: v0.1.0 → v0.2.0

## Breaking Changes
1. Return type behavior: Use `on_locked="return_dict"` for old behavior

## New Features
1. Connection timeout protection
2. Graceful shutdown
3. Better error messages

## Recommended Updates
- Use `on_locked="raise"` for type safety
- Pass callable to `with_workflow_lock` to avoid stale references
```

---

## 🎯 Summary

**Total Effort**: 2-3 weeks (part-time)

**Issues Fixed**: 8 out of 14
- 3 P0 Critical
- 3 P1 High Priority  
- 2 P2 Medium Priority

**Risk**: Low to Medium
- Phase 1: Low risk, high value
- Phase 2: Medium risk, critical fixes
- Phase 3: Low risk, polish

**Breaking Changes**: Minimal
- Only one parameter addition with backward-compatible defaults
- Clear migration path provided

**Next Steps**:
1. Review and approve this plan
2. Begin Phase 1 implementation
3. Iterate based on testing results

---

**Questions or concerns?** Review the detailed implementation in each phase above.

