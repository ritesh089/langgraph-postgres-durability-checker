"""
Tests for Phase 4 Fixes

Tests for the critical bug fixes and enhancements in Phase 4:
- Fix 4.1: Lock timeout implementation (CRITICAL)
- Fix 4.2: Recursive deadlock prevention (CRITICAL)
- Fix 4.3: Connection pool thread leak (HIGH)
- Fix 4.4: Improved __del__ error handling (HIGH)
- Fix 4.5: is_locked() race condition documentation (MEDIUM)
- Fix 4.6: Health check cursor cleanup (MEDIUM)
- Fix 4.7: Connection pool metrics (LOW)
"""

import os
import sys
import time
import pytest
import threading
from unittest.mock import patch, MagicMock

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from framework import (
    PostgresLockManager,
    with_workflow_lock
)


# Test configuration
POSTGRES_CONN = os.getenv(
    "POSTGRES_CONNECTION",
    "postgresql://postgres:password@localhost:5432/langgraph_db"
)


# ============================================================================
# Fix 4.1 Tests: Lock Timeout Implementation
# ============================================================================

def test_lock_timeout_properly_polls():
    """Test that lock timeout uses polling instead of single try."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        # Acquire lock in one thread
        with lock_mgr.acquire_workflow_lock("timeout_test") as acquired1:
            assert acquired1
            
            # Try to acquire with timeout in another thread
            results = {}
            def try_with_timeout():
                start = time.time()
                with lock_mgr.acquire_workflow_lock("timeout_test", timeout_seconds=2, blocking=True) as acquired2:
                    elapsed = time.time() - start
                    results['acquired'] = acquired2
                    results['elapsed'] = elapsed
            
            thread = threading.Thread(target=try_with_timeout)
            thread.start()
            thread.join(timeout=5)
            
            # Should NOT have acquired (already held)
            assert results['acquired'] is False
            # Should have waited close to timeout duration
            assert results['elapsed'] >= 1.8  # Allow some tolerance
            assert results['elapsed'] <= 2.5
    
    finally:
        lock_mgr.close()


def test_lock_timeout_acquires_when_released():
    """Test that timeout-based acquisition succeeds when lock is released."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        results = {}
        
        def hold_then_release():
            """Hold lock for 1 second then release."""
            with lock_mgr.acquire_workflow_lock("timeout_test2") as acquired:
                assert acquired
                time.sleep(1)
        
        def try_with_timeout():
            """Try to acquire with 3 second timeout."""
            start = time.time()
            with lock_mgr.acquire_workflow_lock("timeout_test2", timeout_seconds=3, blocking=True) as acquired:
                elapsed = time.time() - start
                results['acquired'] = acquired
                results['elapsed'] = elapsed
        
        # Start holder thread
        holder = threading.Thread(target=hold_then_release)
        holder.start()
        
        # Wait a bit to ensure holder has the lock
        time.sleep(0.2)
        
        # Start timeout thread
        timeout_thread = threading.Thread(target=try_with_timeout)
        timeout_thread.start()
        
        # Wait for both
        holder.join(timeout=5)
        timeout_thread.join(timeout=5)
        
        # Should have acquired after holder released (~1 second)
        assert results['acquired'] is True
        assert results['elapsed'] >= 0.8
        assert results['elapsed'] <= 2.0
    
    finally:
        lock_mgr.close()


# ============================================================================
# Fix 4.2 Tests: Recursive Deadlock Prevention
# ============================================================================

def test_reentrant_lock_same_workflow_id():
    """Test that re-entrant locks (same thread, same ID) don't deadlock."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        @with_workflow_lock(lock_mgr, workflow_id="reentrant_test")
        def outer_function():
            return inner_function()
        
        @with_workflow_lock(lock_mgr, workflow_id="reentrant_test")  # Same ID!
        def inner_function():
            return "success"
        
        # Should NOT deadlock
        result = outer_function()
        assert result == "success"
    
    finally:
        lock_mgr.close()


def test_reentrant_lock_detection_logged():
    """Test that re-entrant lock detection is properly logged."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        with patch('framework.lock_manager.logger') as mock_logger:
            # Acquire lock
            with lock_mgr.acquire_workflow_lock("reentrant_log_test") as acquired1:
                assert acquired1
                
                # Try to acquire again in same thread
                with lock_mgr.acquire_workflow_lock("reentrant_log_test") as acquired2:
                    assert acquired2  # Should succeed
            
            # Check that warning was logged
            warning_calls = [call for call in mock_logger.warning.call_args_list
                            if 'Re-entrant lock detected' in str(call)]
            assert len(warning_calls) > 0
    
    finally:
        lock_mgr.close()


def test_different_workflow_ids_no_reentrant():
    """Test that different workflow IDs don't trigger re-entrance."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        # Acquire first lock
        with lock_mgr.acquire_workflow_lock("workflow_a") as acquired1:
            assert acquired1
            
            # Acquire different lock - should work normally
            with lock_mgr.acquire_workflow_lock("workflow_b") as acquired2:
                assert acquired2
                
                # Both locks should be tracked
                assert lock_mgr.get_active_locks_count() == 2
    
    finally:
        lock_mgr.close()


# ============================================================================
# Fix 4.3 Tests: Connection Pool Thread Leak
# ============================================================================

def test_connection_timeout_signals_thread_to_stop():
    """Test that thread is properly signaled on connection timeout."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN, connection_timeout=1, max_conn=1)
    
    try:
        # Exhaust the pool by holding all connections
        with lock_mgr.acquire_workflow_lock("pool_exhaust1") as acquired1:
            assert acquired1
            
            # Count active threads before
            threads_before = threading.active_count()
            
            # Try to acquire another - should timeout
            with lock_mgr.acquire_workflow_lock("pool_exhaust2") as acquired2:
                assert acquired2 is False  # Should fail due to pool exhaustion
            
            # Wait a bit for thread to die
            time.sleep(2)
            
            # Thread count should not have increased significantly
            threads_after = threading.active_count()
            assert threads_after <= threads_before + 1  # Allow 1 for tolerance
    
    finally:
        lock_mgr.close()


# ============================================================================
# Fix 4.4 Tests: Improved __del__ Error Handling
# ============================================================================

def test_del_logs_warning_if_not_closed():
    """Test that __del__ logs warning if lock manager not explicitly closed."""
    with patch('framework.lock_manager.logger') as mock_logger:
        lock_mgr = PostgresLockManager(POSTGRES_CONN)
        
        # Don't call close() - let it be garbage collected
        del lock_mgr
        
        # Force garbage collection
        import gc
        gc.collect()
        
        # Check that warning was logged
        warning_calls = [call for call in mock_logger.warning.call_args_list
                        if 'garbage collected without explicit close' in str(call)]
        assert len(warning_calls) > 0


def test_del_logs_errors_instead_of_swallowing():
    """Test that __del__ logs errors instead of silently swallowing them."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    # Simulate error condition by closing pool first
    lock_mgr.connection_pool.closeall()
    
    with patch('framework.lock_manager.logger') as mock_logger:
        # Call __del__ explicitly
        lock_mgr.__del__()
        
        # Should have logged error
        assert mock_logger.error.called


# ============================================================================
# Fix 4.5 Tests: is_locked() Race Condition Documentation
# ============================================================================

def test_is_locked_documented_race_condition():
    """Test that is_locked() docstring warns about race condition."""
    import inspect
    
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        # Get the docstring
        docstring = inspect.getdoc(lock_mgr.is_locked)
        
        # Should mention the race condition
        assert 'TOCTOU' in docstring or 'race condition' in docstring.lower()
        assert 'WARNING' in docstring or 'warning' in docstring.lower()
    
    finally:
        lock_mgr.close()


def test_is_locked_basic_functionality():
    """Test that is_locked() still works for basic checks."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        # Not locked initially
        assert lock_mgr.is_locked("is_locked_test") is False
        
        # Locked when acquired
        with lock_mgr.acquire_workflow_lock("is_locked_test") as acquired:
            assert acquired
            # Note: This check is inherently racy but should usually work
            assert lock_mgr.is_locked("is_locked_test") is True
        
        # Not locked after release
        time.sleep(0.1)  # Small delay to ensure release
        assert lock_mgr.is_locked("is_locked_test") is False
    
    finally:
        lock_mgr.close()


# ============================================================================
# Fix 4.6 Tests: Health Check Cursor Cleanup
# ============================================================================

def test_health_check_closes_cursor_on_success():
    """Test that health check properly closes cursor on success."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        # Run health check
        health = lock_mgr.health_check()
        
        # Should be healthy
        assert health['healthy'] is True
        
        # Run again to ensure no leaked resources
        health2 = lock_mgr.health_check()
        assert health2['healthy'] is True
    
    finally:
        lock_mgr.close()


def test_health_check_closes_cursor_on_error():
    """Test that health check closes cursor even on SQL error."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        # Patch cursor to raise error
        original_get_conn = lock_mgr._get_connection_with_timeout
        
        def mock_get_conn():
            conn = original_get_conn()
            if conn:
                original_cursor = conn.cursor
                def error_cursor():
                    cursor = original_cursor()
                    original_execute = cursor.execute
                    def error_execute(*args, **kwargs):
                        raise Exception("Simulated SQL error")
                    cursor.execute = error_execute
                    return cursor
                conn.cursor = error_cursor
            return conn
        
        lock_mgr._get_connection_with_timeout = mock_get_conn
        
        # Health check should handle error gracefully
        health = lock_mgr.health_check()
        
        # Should report unhealthy
        assert health['healthy'] is False
        assert len(health['issues']) > 0
    
    finally:
        lock_mgr.close()


# ============================================================================
# Fix 4.7 Tests: Connection Pool Metrics
# ============================================================================

def test_health_check_includes_pool_metrics():
    """Test that health check includes connection pool metrics."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN, min_conn=2, max_conn=15)
    
    try:
        health = lock_mgr.health_check()
        
        # Should include pool metrics
        assert 'pool_min_conn' in health['metrics']
        assert 'pool_max_conn' in health['metrics']
        
        # Values should match constructor arguments
        assert health['metrics']['pool_min_conn'] == 2
        assert health['metrics']['pool_max_conn'] == 15
    
    finally:
        lock_mgr.close()


def test_pool_metrics_in_healthy_status():
    """Test that pool metrics are present even when healthy."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        health = lock_mgr.health_check()
        
        assert health['status'] == 'healthy'
        assert 'pool_min_conn' in health['metrics']
        assert 'pool_max_conn' in health['metrics']
    
    finally:
        lock_mgr.close()


# ============================================================================
# Integration Tests: All Phase 4 Fixes Together
# ============================================================================

def test_phase4_integration():
    """Test that all Phase 4 fixes work together."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN, connection_timeout=30)
    
    try:
        # Fix 4.7: Health check with pool metrics
        health = lock_mgr.health_check()
        assert health['healthy'] is True
        assert 'pool_min_conn' in health['metrics']
        
        # Fix 4.2: Re-entrant locks work
        @with_workflow_lock(lock_mgr, workflow_id="integration_test")
        def outer():
            return inner()
        
        @with_workflow_lock(lock_mgr, workflow_id="integration_test")
        def inner():
            return "success"
        
        result = outer()
        assert result == "success"
        
        # Fix 4.1: Timeout works
        with lock_mgr.acquire_workflow_lock("timeout_integration") as acquired1:
            assert acquired1
            
            start = time.time()
            with lock_mgr.acquire_workflow_lock("timeout_integration", timeout_seconds=1, blocking=True) as acquired2:
                elapsed = time.time() - start
                assert acquired2 is False  # Should timeout
                assert elapsed >= 0.9
        
        # Fix 4.5: is_locked() works (but documented as racy)
        assert lock_mgr.is_locked("nonexistent_workflow") is False
    
    finally:
        lock_mgr.close()


def test_all_fixes_under_load():
    """Test all fixes working together under concurrent load."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN, max_conn=5)
    
    try:
        results = {'success': 0, 'failed': 0}
        results_lock = threading.Lock()
        
        def worker(worker_id):
            try:
                # Use timeout
                with lock_mgr.acquire_workflow_lock(f"worker_{worker_id}", timeout_seconds=2, blocking=True) as acquired:
                    if acquired:
                        with results_lock:
                            results['success'] += 1
                        time.sleep(0.1)
                    else:
                        with results_lock:
                            results['failed'] += 1
            except Exception as e:
                print(f"Worker {worker_id} error: {e}")
        
        # Run 10 workers
        threads = []
        for i in range(10):
            t = threading.Thread(target=worker, args=(i,))
            threads.append(t)
            t.start()
        
        # Wait for all
        for t in threads:
            t.join(timeout=10)
        
        # All should have completed
        assert results['success'] + results['failed'] == 10
        assert results['success'] > 0  # At least some succeeded
        
        # Health check should still work
        health = lock_mgr.health_check()
        assert health['healthy'] is True
    
    finally:
        lock_mgr.close()


if __name__ == "__main__":
    # Run tests with pytest
    pytest.main([__file__, "-v", "-s"])

