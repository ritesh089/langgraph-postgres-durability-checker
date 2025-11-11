"""
Tests for Phase 5 Fixes: Input Validation and Advanced Safety

Tests cover:
- FIX 5.1: Parameter validation in __init__
- FIX 5.2: timeout_seconds validation (including 0)
- FIX 5.3: workflow_id validation
- FIX 5.4: Connection health checks (verify_lock_still_held)
- FIX 5.5: Race condition protection in close()
- FIX 5.6: Retry parameter validation
- FIX 5.7: Singleton signal handler manager

Run with: pytest tests/test_phase5_fixes.py -v
"""

import pytest
import time
import threading
import os
from framework.lock_manager import PostgresLockManager, create_lock_manager_with_retry, _signal_handler_manager


# Test database connection
POSTGRES_CONN = os.getenv(
    "POSTGRES_CONN",
    "postgresql://postgres:postgres@localhost:5432/langgraph_db"
)


class TestFix51_InitValidation:
    """FIX 5.1: Test parameter validation in __init__"""
    
    def test_empty_connection_string(self):
        """Should reject empty connection string"""
        with pytest.raises(ValueError, match="connection_string cannot be empty"):
            PostgresLockManager("", min_conn=1, max_conn=5)
    
    def test_whitespace_only_connection_string(self):
        """Should reject whitespace-only connection string"""
        with pytest.raises(ValueError, match="connection_string cannot be empty"):
            PostgresLockManager("   ", min_conn=1, max_conn=5)
    
    def test_min_conn_zero(self):
        """Should reject min_conn=0"""
        with pytest.raises(ValueError, match="min_conn must be >= 1"):
            PostgresLockManager(POSTGRES_CONN, min_conn=0, max_conn=5)
    
    def test_min_conn_negative(self):
        """Should reject negative min_conn"""
        with pytest.raises(ValueError, match="min_conn must be >= 1"):
            PostgresLockManager(POSTGRES_CONN, min_conn=-1, max_conn=5)
    
    def test_max_conn_zero(self):
        """Should reject max_conn=0"""
        with pytest.raises(ValueError, match="max_conn must be >= 1"):
            PostgresLockManager(POSTGRES_CONN, min_conn=1, max_conn=0)
    
    def test_max_conn_negative(self):
        """Should reject negative max_conn"""
        with pytest.raises(ValueError, match="max_conn must be >= 1"):
            PostgresLockManager(POSTGRES_CONN, min_conn=1, max_conn=-1)
    
    def test_min_greater_than_max(self):
        """Should reject min_conn > max_conn"""
        with pytest.raises(ValueError, match="cannot be greater than max_conn"):
            PostgresLockManager(POSTGRES_CONN, min_conn=10, max_conn=5)
    
    def test_connection_timeout_zero(self):
        """Should reject connection_timeout=0"""
        with pytest.raises(ValueError, match="connection_timeout must be > 0"):
            PostgresLockManager(POSTGRES_CONN, connection_timeout=0)
    
    def test_connection_timeout_negative(self):
        """Should reject negative connection_timeout"""
        with pytest.raises(ValueError, match="connection_timeout must be > 0"):
            PostgresLockManager(POSTGRES_CONN, connection_timeout=-10)
    
    def test_valid_parameters(self):
        """Should accept valid parameters"""
        lock_mgr = PostgresLockManager(
            POSTGRES_CONN,
            min_conn=2,
            max_conn=8,
            connection_timeout=60,
            auto_cleanup_on_signals=False
        )
        assert lock_mgr.connection_timeout == 60
        lock_mgr.close()


class TestFix52_TimeoutValidation:
    """FIX 5.2: Test timeout_seconds validation"""
    
    def test_negative_timeout(self):
        """Should reject negative timeout_seconds"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            with pytest.raises(ValueError, match="timeout_seconds must be >= 0"):
                with lock_mgr.acquire_workflow_lock("test", timeout_seconds=-1):
                    pass
        finally:
            lock_mgr.close()
    
    def test_zero_timeout_works(self):
        """FIX 5.2: timeout_seconds=0 should try once and return immediately"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            # First lock should succeed
            start = time.time()
            with lock_mgr.acquire_workflow_lock("test_zero", timeout_seconds=0, blocking=True) as acquired1:
                elapsed = time.time() - start
                assert acquired1, "First lock should succeed"
                assert elapsed < 0.5, f"Should be nearly instant, took {elapsed}s"
                
                # Second lock with timeout=0 should fail immediately (already held)
                start2 = time.time()
                with lock_mgr.acquire_workflow_lock("test_zero", timeout_seconds=0, blocking=True) as acquired2:
                    elapsed2 = time.time() - start2
                    assert not acquired2, "Second lock should fail (already held)"
                    assert elapsed2 < 0.5, f"Should fail quickly, took {elapsed2}s"
        finally:
            lock_mgr.close()
    
    def test_none_timeout_blocks(self):
        """timeout_seconds=None should block indefinitely"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        acquired_second = threading.Event()
        
        def hold_lock():
            with lock_mgr.acquire_workflow_lock("test_none", timeout_seconds=None) as acquired:
                if acquired:
                    time.sleep(1)  # Hold for 1 second
        
        def try_acquire():
            # This should block until first lock is released
            with lock_mgr.acquire_workflow_lock("test_none", timeout_seconds=None) as acquired:
                if acquired:
                    acquired_second.set()
        
        try:
            t1 = threading.Thread(target=hold_lock)
            t1.start()
            time.sleep(0.2)  # Let first lock acquire
            
            t2 = threading.Thread(target=try_acquire)
            start = time.time()
            t2.start()
            
            t1.join()
            t2.join(timeout=3)
            
            elapsed = time.time() - start
            assert acquired_second.is_set(), "Second lock should eventually succeed"
            assert 0.8 < elapsed < 2, f"Should wait ~1s, took {elapsed}s"
        finally:
            lock_mgr.close()
    
    def test_positive_timeout(self):
        """Positive timeout should poll and timeout"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            # Acquire first lock
            with lock_mgr.acquire_workflow_lock("test_positive") as acquired1:
                assert acquired1
                
                # Try to acquire with 1s timeout
                start = time.time()
                with lock_mgr.acquire_workflow_lock("test_positive", timeout_seconds=1, blocking=True) as acquired2:
                    elapsed = time.time() - start
                    assert not acquired2, "Should timeout"
                    assert 0.9 < elapsed < 1.5, f"Should timeout after ~1s, took {elapsed}s"
        finally:
            lock_mgr.close()


class TestFix53_WorkflowIdValidation:
    """FIX 5.3: Test workflow_id validation"""
    
    def test_empty_workflow_id(self):
        """Should reject empty workflow_id"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            with pytest.raises(ValueError, match="workflow_id cannot be empty"):
                with lock_mgr.acquire_workflow_lock(""):
                    pass
        finally:
            lock_mgr.close()
    
    def test_whitespace_only_workflow_id(self):
        """Should reject whitespace-only workflow_id"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            with pytest.raises(ValueError, match="workflow_id cannot be empty"):
                with lock_mgr.acquire_workflow_lock("   "):
                    pass
        finally:
            lock_mgr.close()
    
    def test_valid_workflow_ids(self):
        """Should accept various valid workflow_ids"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            # Normal string
            with lock_mgr.acquire_workflow_lock("workflow_123") as acquired:
                assert acquired
            
            # With special characters
            with lock_mgr.acquire_workflow_lock("workflow-with-dashes_123") as acquired:
                assert acquired
            
            # Unicode
            with lock_mgr.acquire_workflow_lock("workflow_测试_123") as acquired:
                assert acquired
            
            # Very long
            long_id = "a" * 500
            with lock_mgr.acquire_workflow_lock(long_id) as acquired:
                assert acquired
        finally:
            lock_mgr.close()


class TestFix54_LockHealthCheck:
    """FIX 5.4: Test verify_lock_still_held"""
    
    def test_verify_lock_when_held(self):
        """Should return True when lock is held"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            with lock_mgr.acquire_workflow_lock("health_test") as acquired:
                assert acquired
                # Lock is held, should verify successfully
                assert lock_mgr.verify_lock_still_held("health_test") is True
        finally:
            lock_mgr.close()
    
    def test_verify_lock_when_not_held(self):
        """Should return False when lock is not held"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            # Don't acquire lock, just check
            assert lock_mgr.verify_lock_still_held("not_held") is False
        finally:
            lock_mgr.close()
    
    def test_verify_after_release(self):
        """Should return False after lock is released"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            with lock_mgr.acquire_workflow_lock("release_test") as acquired:
                assert acquired
            
            # Lock released, should return False
            assert lock_mgr.verify_lock_still_held("release_test") is False
        finally:
            lock_mgr.close()
    
    def test_verify_empty_workflow_id(self):
        """Should reject empty workflow_id"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            with pytest.raises(ValueError, match="workflow_id cannot be empty"):
                lock_mgr.verify_lock_still_held("")
        finally:
            lock_mgr.close()
    
    def test_long_running_workflow_health_checks(self):
        """Simulate long-running workflow with periodic health checks"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            with lock_mgr.acquire_workflow_lock("long_running") as acquired:
                assert acquired
                
                # Simulate processing batches
                for i in range(5):
                    # Check lock health before processing
                    assert lock_mgr.verify_lock_still_held("long_running"), \
                        f"Lock should still be held at batch {i}"
                    time.sleep(0.1)  # Simulate work
                
                # Final check
                assert lock_mgr.verify_lock_still_held("long_running")
        finally:
            lock_mgr.close()


class TestFix55_CloseRaceCondition:
    """FIX 5.5: Test race condition protection in close()"""
    
    def test_close_is_idempotent(self):
        """Multiple close() calls should not crash"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        lock_mgr.close()
        lock_mgr.close()  # Should not crash
        lock_mgr.close()  # Should not crash
    
    def test_concurrent_close_calls(self):
        """Concurrent close() calls should be safe"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        
        def close_lock_mgr():
            try:
                lock_mgr.close()
            except Exception as e:
                pytest.fail(f"close() raised exception: {e}")
        
        threads = [threading.Thread(target=close_lock_mgr) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    
    def test_operations_fail_after_close(self):
        """Operations should fail cleanly after close()"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        lock_mgr.close()
        
        # Should raise clear error
        with pytest.raises(RuntimeError, match="has been closed"):
            with lock_mgr.acquire_workflow_lock("test"):
                pass
    
    def test_close_with_active_locks(self):
        """close() should cleanup active locks"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        
        # Acquire lock in separate thread
        lock_acquired = threading.Event()
        lock_released = threading.Event()
        
        def hold_lock():
            with lock_mgr.acquire_workflow_lock("held_lock") as acquired:
                if acquired:
                    lock_acquired.set()
                    time.sleep(2)  # Hold for 2 seconds
            lock_released.set()
        
        t = threading.Thread(target=hold_lock)
        t.start()
        lock_acquired.wait(timeout=2)
        
        # Close while lock is held
        lock_mgr.close()
        
        # Thread should complete
        t.join(timeout=3)
        assert lock_released.is_set()


class TestFix56_RetryValidation:
    """FIX 5.6: Test parameter validation in create_lock_manager_with_retry"""
    
    def test_empty_connection_string(self):
        """Should reject empty connection string"""
        with pytest.raises(ValueError, match="connection_string cannot be empty"):
            create_lock_manager_with_retry("", max_attempts=3)
    
    def test_max_attempts_zero(self):
        """Should reject max_attempts=0"""
        with pytest.raises(ValueError, match="max_attempts must be >= 1"):
            create_lock_manager_with_retry(POSTGRES_CONN, max_attempts=0)
    
    def test_max_attempts_negative(self):
        """Should reject negative max_attempts"""
        with pytest.raises(ValueError, match="max_attempts must be >= 1"):
            create_lock_manager_with_retry(POSTGRES_CONN, max_attempts=-1)
    
    def test_negative_delay(self):
        """Should reject negative delay"""
        with pytest.raises(ValueError, match="delay must be >= 0"):
            create_lock_manager_with_retry(POSTGRES_CONN, delay=-1.0)
    
    def test_zero_delay_accepted(self):
        """delay=0 should be accepted (no sleep between retries)"""
        # This will fail to connect to bad URL but should not crash on validation
        try:
            create_lock_manager_with_retry(
                "postgresql://invalid:invalid@localhost:99999/invalid",
                max_attempts=1,
                delay=0,
                auto_cleanup_on_signals=False
            )
        except Exception as e:
            # Should fail on connection, not validation
            assert "delay" not in str(e).lower()
    
    def test_valid_parameters(self):
        """Should succeed with valid parameters"""
        lock_mgr = create_lock_manager_with_retry(
            POSTGRES_CONN,
            max_attempts=3,
            delay=0.1,
            auto_cleanup_on_signals=False
        )
        assert lock_mgr is not None
        lock_mgr.close()


class TestFix57_SingletonSignalHandler:
    """FIX 5.7: Test singleton signal handler manager"""
    
    def test_multiple_managers_share_handler(self):
        """Multiple lock managers should share signal handler"""
        mgr1 = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=True)
        mgr2 = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=True)
        mgr3 = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=True)
        
        try:
            # All should be registered with singleton
            with _signal_handler_manager._lock:
                manager_count = len(_signal_handler_manager._lock_managers)
                assert manager_count >= 3, f"Expected at least 3 managers, got {manager_count}"
        finally:
            mgr1.close()
            mgr2.close()
            mgr3.close()
    
    def test_manager_unregistered_on_close(self):
        """Lock manager should be unregistered on close()"""
        initial_count = len(_signal_handler_manager._lock_managers)
        
        mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=True)
        after_create = len(_signal_handler_manager._lock_managers)
        assert after_create == initial_count + 1
        
        mgr.close()
        after_close = len(_signal_handler_manager._lock_managers)
        assert after_close == initial_count
    
    def test_handler_registered_only_once(self):
        """Signal handlers should be registered only once"""
        # Create multiple managers
        managers = [
            PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=True)
            for _ in range(3)
        ]
        
        try:
            # Handler should be registered only once
            assert _signal_handler_manager._handlers_registered is True
        finally:
            for mgr in managers:
                mgr.close()


class TestIntegration:
    """Integration tests for Phase 5 fixes"""
    
    def test_full_workflow_with_validation(self):
        """Test complete workflow with all Phase 5 validations"""
        # Valid parameters
        lock_mgr = create_lock_manager_with_retry(
            POSTGRES_CONN,
            max_attempts=3,
            delay=0.5,
            min_conn=1,
            max_conn=5,
            connection_timeout=30,
            auto_cleanup_on_signals=False
        )
        
        try:
            # Valid workflow_id and timeout
            with lock_mgr.acquire_workflow_lock("integration_test", timeout_seconds=5) as acquired:
                assert acquired
                
                # Verify lock is held
                assert lock_mgr.verify_lock_still_held("integration_test")
                
                # Simulate work
                time.sleep(0.2)
                
                # Check again
                assert lock_mgr.verify_lock_still_held("integration_test")
            
            # Verify lock is released
            assert not lock_mgr.verify_lock_still_held("integration_test")
        finally:
            lock_mgr.close()
    
    def test_error_messages_are_clear(self):
        """Ensure validation errors have clear messages"""
        # Empty connection string
        try:
            PostgresLockManager("")
            pytest.fail("Should have raised ValueError")
        except ValueError as e:
            assert "connection_string" in str(e).lower()
        
        # Invalid pool size
        try:
            PostgresLockManager(POSTGRES_CONN, min_conn=10, max_conn=5)
            pytest.fail("Should have raised ValueError")
        except ValueError as e:
            assert "greater than" in str(e).lower()
            assert "max_conn" in str(e).lower()
        
        # Invalid timeout
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            with lock_mgr.acquire_workflow_lock("test", timeout_seconds=-5):
                pass
            pytest.fail("Should have raised ValueError")
        except ValueError as e:
            assert "timeout_seconds" in str(e).lower()
            assert ">= 0" in str(e)
        finally:
            lock_mgr.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])

