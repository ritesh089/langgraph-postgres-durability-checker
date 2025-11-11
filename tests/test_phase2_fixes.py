"""
Tests for Phase 2 Fixes

Tests for the critical infrastructure improvements in Phase 2:
- Fix 2.1: Connection pool exhaustion protection
- Fix 2.2: Stale lock manager detection
- Fix 2.3: Graceful signal handler shutdown
"""

import os
import sys
import time
import pytest
import threading
import signal
from unittest.mock import Mock, patch

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from framework import PostgresLockManager, with_workflow_lock
from framework.workflow_executor import WorkflowAlreadyRunningError


# Test configuration
POSTGRES_CONN = os.getenv(
    "POSTGRES_CONNECTION",
    "postgresql://postgres:password@localhost:5432/langgraph_db"
)


# ============================================================================
# Fix 2.1 Tests: Connection Pool Exhaustion Protection
# ============================================================================

def test_connection_timeout_parameter():
    """Test that connection_timeout parameter is accepted and stored."""
    lock_mgr = PostgresLockManager(
        POSTGRES_CONN,
        min_conn=1,
        max_conn=5,
        connection_timeout=10
    )
    
    try:
        assert lock_mgr.connection_timeout == 10
    finally:
        lock_mgr.close()


def test_connection_pool_timeout_prevents_hang():
    """
    Test that connection pool exhaustion results in timeout rather than hanging.
    
    This test creates a small pool and exhausts it, then verifies that 
    subsequent attempts timeout gracefully instead of blocking forever.
    """
    lock_mgr = PostgresLockManager(
        POSTGRES_CONN,
        min_conn=1,
        max_conn=2,
        connection_timeout=3  # Short timeout for testing
    )
    
    try:
        # Acquire locks to exhaust the pool
        acquired_locks = []
        
        for i in range(2):
            ctx_mgr = lock_mgr.acquire_workflow_lock(f"exhaust_test_{i}")
            acquired = ctx_mgr.__enter__()
            if acquired:
                acquired_locks.append(ctx_mgr)
        
        assert len(acquired_locks) == 2
        assert lock_mgr.get_active_locks_count() == 2
        
        # Now try to acquire another lock - should timeout
        start_time = time.time()
        with lock_mgr.acquire_workflow_lock("timeout_test") as acquired:
            elapsed = time.time() - start_time
            
            # Should NOT acquire lock (pool exhausted)
            assert not acquired
            
            # Should timeout quickly (within timeout + 1s buffer)
            assert elapsed < 5, f"Took too long to timeout: {elapsed}s"
        
        # Cleanup
        for ctx_mgr in acquired_locks:
            ctx_mgr.__exit__(None, None, None)
        
    finally:
        lock_mgr.close()


def test_connection_timeout_logs_useful_info():
    """Test that timeout logs include helpful information."""
    lock_mgr = PostgresLockManager(
        POSTGRES_CONN,
        min_conn=1,
        max_conn=1,
        connection_timeout=2
    )
    
    try:
        # Exhaust pool
        with lock_mgr.acquire_workflow_lock("first") as acquired_first:
            assert acquired_first
            
            # Try to get another - should timeout and log
            with patch('framework.lock_manager.logger') as mock_logger:
                with lock_mgr.acquire_workflow_lock("second") as acquired_second:
                    assert not acquired_second
                    
                    # Verify error was logged with useful info
                    assert mock_logger.error.called
                    error_message = mock_logger.error.call_args[0][0]
                    assert "timeout" in error_message.lower()
                    assert "2s" in error_message or "2 s" in error_message
    
    finally:
        lock_mgr.close()


# ============================================================================
# Fix 2.2 Tests: Stale Lock Manager Detection
# ============================================================================

def test_lock_manager_tracks_closed_state():
    """Test that lock manager properly tracks its closed state."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    assert not lock_mgr.is_closed()
    
    lock_mgr.close()
    
    assert lock_mgr.is_closed()


def test_closed_lock_manager_raises_error():
    """Test that using a closed lock manager raises clear error."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    # Close the manager
    lock_mgr.close()
    
    # Attempting to acquire lock should raise RuntimeError
    with pytest.raises(RuntimeError, match="closed"):
        with lock_mgr.acquire_workflow_lock("test") as acquired:
            pass


def test_closed_lock_manager_error_message_is_helpful():
    """Test that error message provides helpful guidance."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    lock_mgr.close()
    
    try:
        with lock_mgr.acquire_workflow_lock("test") as acquired:
            pass
        pytest.fail("Should have raised RuntimeError")
    except RuntimeError as e:
        error_msg = str(e)
        assert "closed" in error_msg.lower()
        assert "new instance" in error_msg.lower()


def test_decorator_with_closed_lock_manager():
    """Test that decorator detects closed lock manager."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    @with_workflow_lock(lock_mgr, on_locked="raise")
    def test_func():
        return "result"
    
    # Should work before closing
    result = test_func()
    assert result == "result"
    
    # Close the manager
    lock_mgr.close()
    
    # Should raise RuntimeError after closing
    with pytest.raises(RuntimeError, match="closed"):
        test_func()


# ============================================================================
# Fix 2.3 Tests: Graceful Signal Handler Shutdown
# ============================================================================

def test_shutdown_requested_tracking():
    """Test that shutdown state is properly tracked."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
    
    try:
        assert not lock_mgr.is_shutdown_requested()
        
        # Manually set shutdown
        lock_mgr._shutdown_requested.set()
        
        assert lock_mgr.is_shutdown_requested()
    finally:
        lock_mgr.close()


def test_graceful_shutdown_waits_for_active_locks():
    """
    Test that graceful shutdown waits for active locks to be released.
    
    Note: This test doesn't actually send signals to avoid interfering 
    with the test process. It tests the logic in isolation.
    """
    lock_mgr = PostgresLockManager(
        POSTGRES_CONN,
        auto_cleanup_on_signals=False
    )
    
    try:
        # Set a short grace period for testing
        lock_mgr._shutdown_grace_period = 5
        
        # Acquire a lock
        with lock_mgr.acquire_workflow_lock("test_graceful") as acquired:
            assert acquired
            assert lock_mgr.get_active_locks_count() == 1
            
            # Simulate shutdown request
            lock_mgr._shutdown_requested.set()
            
            # Lock should still be held
            assert lock_mgr.get_active_locks_count() == 1
        
        # After exiting context, lock should be released
        assert lock_mgr.get_active_locks_count() == 0
    
    finally:
        lock_mgr.close()


def test_shutdown_grace_period_configurable():
    """Test that grace period can be configured."""
    lock_mgr = PostgresLockManager(
        POSTGRES_CONN,
        auto_cleanup_on_signals=False
    )
    
    try:
        # Default grace period
        assert lock_mgr._shutdown_grace_period == 30
        
        # Can be modified
        lock_mgr._shutdown_grace_period = 60
        assert lock_mgr._shutdown_grace_period == 60
    finally:
        lock_mgr.close()


# ============================================================================
# Integration Tests: All Phase 2 Fixes Together
# ============================================================================

def test_phase2_integration():
    """
    Integration test verifying all Phase 2 fixes work together.
    """
    # Create lock manager with Phase 2 features
    lock_mgr = PostgresLockManager(
        POSTGRES_CONN,
        min_conn=2,
        max_conn=5,
        connection_timeout=10,
        auto_cleanup_on_signals=False  # Don't interfere with test runner
    )
    
    try:
        # Test Fix 2.2: Lock manager not closed
        assert not lock_mgr.is_closed()
        
        # Test Fix 2.3: Shutdown not requested
        assert not lock_mgr.is_shutdown_requested()
        
        # Test Fix 2.1: Connection timeout configured
        assert lock_mgr.connection_timeout == 10
        
        # Acquire and release a lock
        with lock_mgr.acquire_workflow_lock("integration_test") as acquired:
            assert acquired
            
            # Verify lock is tracked
            assert lock_mgr.get_active_locks_count() == 1
        
        # Lock released
        assert lock_mgr.get_active_locks_count() == 0
        
        # Close manager
        lock_mgr.close()
        
        # Test Fix 2.2: Closed state detected
        assert lock_mgr.is_closed()
        
        # Test Fix 2.2: Using closed manager raises error
        with pytest.raises(RuntimeError):
            with lock_mgr.acquire_workflow_lock("should_fail") as acquired:
                pass
    
    finally:
        if not lock_mgr.is_closed():
            lock_mgr.close()


def test_connection_timeout_with_concurrent_workflows():
    """
    Test connection timeout behavior with multiple concurrent workflows.
    """
    lock_mgr = PostgresLockManager(
        POSTGRES_CONN,
        min_conn=1,
        max_conn=3,
        connection_timeout=5
    )
    
    try:
        results = []
        
        def workflow(workflow_id):
            with lock_mgr.acquire_workflow_lock(workflow_id) as acquired:
                results.append({
                    'workflow_id': workflow_id,
                    'acquired': acquired
                })
                if acquired:
                    time.sleep(1)  # Simulate work
        
        # Launch 5 workflows concurrently (pool max is 3)
        threads = []
        for i in range(5):
            thread = threading.Thread(target=workflow, args=(f"workflow_{i}",))
            thread.start()
            threads.append(thread)
        
        # Wait for all to complete
        for thread in threads:
            thread.join(timeout=15)
        
        # All workflows should complete (some might timeout gracefully)
        assert len(results) == 5
        
        # At least some should have acquired locks
        acquired_count = sum(1 for r in results if r['acquired'])
        assert acquired_count >= 3, "At least pool_size workflows should acquire locks"
        
    finally:
        lock_mgr.close()


def test_all_phase2_fixes_prevent_hangs():
    """
    Comprehensive test ensuring Phase 2 fixes prevent various hang scenarios.
    """
    lock_mgr = PostgresLockManager(
        POSTGRES_CONN,
        min_conn=1,
        max_conn=2,
        connection_timeout=3
    )
    
    try:
        # Scenario 1: Pool exhaustion doesn't hang
        with lock_mgr.acquire_workflow_lock("test1") as acq1:
            with lock_mgr.acquire_workflow_lock("test2") as acq2:
                # Pool is now exhausted
                start = time.time()
                with lock_mgr.acquire_workflow_lock("test3") as acq3:
                    elapsed = time.time() - start
                    assert not acq3  # Should not acquire
                    assert elapsed < 5  # Should timeout quickly
        
        # Scenario 2: Closed manager doesn't hang
        lock_mgr.close()
        
        with pytest.raises(RuntimeError):
            with lock_mgr.acquire_workflow_lock("test4") as acq4:
                pass
        
        # Test completed without hanging!
        
    finally:
        if not lock_mgr.is_closed():
            lock_mgr.close()


if __name__ == "__main__":
    # Run tests with pytest
    pytest.main([__file__, "-v", "-s"])

