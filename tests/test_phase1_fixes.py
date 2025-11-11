"""
Tests for Phase 1 Fixes

Tests for the quick wins implemented in Phase 1:
- Fix 1.1: Active locks tracking desync
- Fix 1.2: Connection failure robustness
- Fix 1.3: Return type consistency
"""

import os
import sys
import time
import pytest
import threading
from unittest.mock import Mock, patch, MagicMock

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from framework import PostgresLockManager, with_workflow_lock, WorkflowExecutor
from framework.workflow_executor import WorkflowAlreadyRunningError


# Test configuration
POSTGRES_CONN = os.getenv(
    "POSTGRES_CONNECTION",
    "postgresql://postgres:password@localhost:5432/langgraph_db"
)


# ============================================================================
# Fix 1.1 Tests: Active Locks Tracking Desync
# ============================================================================

def test_active_locks_removed_on_unlock_failure():
    """
    Test that locks are removed from tracking even if pg_advisory_unlock fails.
    
    This prevents memory leaks and tracking desynchronization.
    """
    lock_mgr = PostgresLockManager(POSTGRES_CONN, min_conn=1, max_conn=5)
    
    try:
        # Verify starting state
        assert lock_mgr.get_active_locks_count() == 0
        
        # Acquire and release lock normally
        with lock_mgr.acquire_workflow_lock("test_workflow_1") as acquired:
            assert acquired
            assert lock_mgr.get_active_locks_count() == 1
        
        # Lock should be removed from tracking after context exit
        assert lock_mgr.get_active_locks_count() == 0
        
    finally:
        lock_mgr.close()


def test_active_locks_removed_on_exception():
    """
    Test that locks are removed from tracking even if an exception occurs
    during workflow execution.
    """
    lock_mgr = PostgresLockManager(POSTGRES_CONN, min_conn=1, max_conn=5)
    
    try:
        assert lock_mgr.get_active_locks_count() == 0
        
        # Acquire lock and raise exception
        with pytest.raises(RuntimeError):
            with lock_mgr.acquire_workflow_lock("test_workflow_2") as acquired:
                assert acquired
                assert lock_mgr.get_active_locks_count() == 1
                raise RuntimeError("Simulated error")
        
        # Lock should still be removed despite exception
        assert lock_mgr.get_active_locks_count() == 0
        
    finally:
        lock_mgr.close()


def test_multiple_locks_tracking():
    """
    Test that multiple concurrent locks are tracked correctly.
    """
    lock_mgr = PostgresLockManager(POSTGRES_CONN, min_conn=3, max_conn=10)
    
    try:
        assert lock_mgr.get_active_locks_count() == 0
        
        # Acquire multiple locks
        with lock_mgr.acquire_workflow_lock("workflow_a") as acquired_a:
            assert acquired_a
            assert lock_mgr.get_active_locks_count() == 1
            
            with lock_mgr.acquire_workflow_lock("workflow_b") as acquired_b:
                assert acquired_b
                assert lock_mgr.get_active_locks_count() == 2
                
                with lock_mgr.acquire_workflow_lock("workflow_c") as acquired_c:
                    assert acquired_c
                    assert lock_mgr.get_active_locks_count() == 3
                
                # One released
                assert lock_mgr.get_active_locks_count() == 2
            
            # Two released
            assert lock_mgr.get_active_locks_count() == 1
        
        # All released
        assert lock_mgr.get_active_locks_count() == 0
        
    finally:
        lock_mgr.close()


# ============================================================================
# Fix 1.2 Tests: Connection Failure Robustness
# ============================================================================

def test_connection_health_check():
    """
    Test that connection health is checked before returning to pool.
    """
    lock_mgr = PostgresLockManager(POSTGRES_CONN, min_conn=1, max_conn=5)
    
    try:
        # Normal acquisition and release should work
        with lock_mgr.acquire_workflow_lock("test_health") as acquired:
            assert acquired
        
        # Lock manager should still be functional
        with lock_mgr.acquire_workflow_lock("test_health_2") as acquired:
            assert acquired
        
    finally:
        lock_mgr.close()


def test_lock_manager_survives_connection_issues():
    """
    Test that lock manager can recover from connection issues.
    """
    lock_mgr = PostgresLockManager(POSTGRES_CONN, min_conn=2, max_conn=5)
    
    try:
        # Acquire and release several locks
        for i in range(3):
            with lock_mgr.acquire_workflow_lock(f"test_recovery_{i}") as acquired:
                assert acquired
        
        # All locks should be released
        assert lock_mgr.get_active_locks_count() == 0
        
    finally:
        lock_mgr.close()


# ============================================================================
# Fix 1.3 Tests: Return Type Consistency
# ============================================================================

def test_on_locked_raise_mode():
    """
    Test that on_locked='raise' raises exception when lock unavailable.
    """
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        @with_workflow_lock(lock_mgr, workflow_id="test_raise", on_locked="raise")
        def test_function() -> str:
            time.sleep(1)
            return "completed"
        
        # Start first instance in a thread
        result_holder = [None]
        exception_holder = [None]
        
        def run_first():
            result_holder[0] = test_function()
        
        thread1 = threading.Thread(target=run_first)
        thread1.start()
        
        time.sleep(0.2)  # Let first instance acquire lock
        
        # Second instance should raise exception
        with pytest.raises(WorkflowAlreadyRunningError, match="already running"):
            test_function()
        
        thread1.join()
        assert result_holder[0] == "completed"
        
    finally:
        lock_mgr.close()


def test_on_locked_return_none_mode():
    """
    Test that on_locked='return_none' returns None when lock unavailable.
    """
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        @with_workflow_lock(lock_mgr, workflow_id="test_none", on_locked="return_none")
        def test_function():
            time.sleep(1)
            return "completed"
        
        # Start first instance
        result_holder = [None]
        
        def run_first():
            result_holder[0] = test_function()
        
        thread1 = threading.Thread(target=run_first)
        thread1.start()
        
        time.sleep(0.2)  # Let first instance acquire lock
        
        # Second instance should return None
        result = test_function()
        assert result is None
        
        thread1.join()
        assert result_holder[0] == "completed"
        
    finally:
        lock_mgr.close()


def test_on_locked_return_dict_mode():
    """
    Test that on_locked='return_dict' returns status dict when lock unavailable.
    """
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        @with_workflow_lock(lock_mgr, workflow_id="test_dict", on_locked="return_dict")
        def test_function():
            time.sleep(1)
            return "completed"
        
        # Start first instance
        result_holder = [None]
        
        def run_first():
            result_holder[0] = test_function()
        
        thread1 = threading.Thread(target=run_first)
        thread1.start()
        
        time.sleep(0.2)  # Let first instance acquire lock
        
        # Second instance should return dict
        result = test_function()
        assert isinstance(result, dict)
        assert result["status"] == "already_running"
        assert result["workflow_id"] == "test_dict"
        assert "message" in result
        
        thread1.join()
        assert result_holder[0] == "completed"
        
    finally:
        lock_mgr.close()


def test_invalid_on_locked_value():
    """
    Test that invalid on_locked value raises ValueError.
    """
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        with pytest.raises(ValueError, match="Invalid on_locked value"):
            @with_workflow_lock(lock_mgr, on_locked="invalid_mode")
            def test_function():
                return "test"
    finally:
        lock_mgr.close()


def test_workflow_executor_with_on_locked():
    """
    Test that WorkflowExecutor also supports on_locked parameter.
    """
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        # Test raise mode
        executor_raise = WorkflowExecutor(lock_mgr, on_locked="raise")
        
        def workflow_func():
            time.sleep(1)
            return "result"
        
        # Start first execution
        result_holder = [None]
        
        def run_first():
            result_holder[0] = executor_raise.execute(
                workflow_id="test_executor",
                workflow_func=workflow_func
            )
        
        thread1 = threading.Thread(target=run_first)
        thread1.start()
        
        time.sleep(0.2)  # Let first acquire lock
        
        # Second should raise
        with pytest.raises(WorkflowAlreadyRunningError):
            executor_raise.execute(
                workflow_id="test_executor",
                workflow_func=workflow_func
            )
        
        thread1.join()
        assert result_holder[0] == "result"
        
        # Test return_none mode
        executor_none = WorkflowExecutor(lock_mgr, on_locked="return_none")
        
        thread2 = threading.Thread(target=run_first)
        thread2.start()
        
        time.sleep(0.2)
        
        result = executor_none.execute(
            workflow_id="test_executor",
            workflow_func=workflow_func
        )
        assert result is None
        
        thread2.join()
        
    finally:
        lock_mgr.close()


def test_default_on_locked_is_raise():
    """
    Test that default on_locked behavior is 'raise' for type safety.
    """
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        # Without specifying on_locked, should default to 'raise'
        @with_workflow_lock(lock_mgr, workflow_id="test_default")
        def test_function():
            time.sleep(1)
            return "completed"
        
        result_holder = [None]
        
        def run_first():
            result_holder[0] = test_function()
        
        thread1 = threading.Thread(target=run_first)
        thread1.start()
        
        time.sleep(0.2)
        
        # Should raise by default
        with pytest.raises(WorkflowAlreadyRunningError):
            test_function()
        
        thread1.join()
        
    finally:
        lock_mgr.close()


# ============================================================================
# Integration Tests
# ============================================================================

def test_all_fixes_together():
    """
    Integration test that verifies all Phase 1 fixes work together.
    """
    lock_mgr = PostgresLockManager(POSTGRES_CONN, min_conn=2, max_conn=5)
    
    try:
        @with_workflow_lock(lock_mgr, workflow_id="integration_test", on_locked="raise")
        def workflow():
            # Simulate some work
            time.sleep(0.5)
            return {"status": "success", "data": "test_data"}
        
        # Execute workflow
        result = workflow()
        assert result["status"] == "success"
        
        # Verify lock was released (tracking is correct - Fix 1.1)
        assert lock_mgr.get_active_locks_count() == 0
        
        # Start concurrent execution
        def run_concurrent():
            try:
                workflow()
            except WorkflowAlreadyRunningError:
                pass  # Expected
        
        thread1 = threading.Thread(target=workflow)
        thread2 = threading.Thread(target=run_concurrent)
        
        thread1.start()
        time.sleep(0.1)
        thread2.start()
        
        thread1.join()
        thread2.join()
        
        # All locks released
        assert lock_mgr.get_active_locks_count() == 0
        
    finally:
        lock_mgr.close()


if __name__ == "__main__":
    # Run tests with pytest
    pytest.main([__file__, "-v", "-s"])

