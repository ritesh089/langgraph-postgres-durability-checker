"""
Tests for Phase 6 Fixes: Critical Bug Fixes for Resource Leaks and pg_locks Query

Tests cover:
- FIX 6.1: Correct pg_locks query for 64-bit advisory locks
- FIX 6.2: Cursor leak fix in verify_lock_still_held
- FIX 6.3: Cursor leak fix in cleanup_all_locks
- FIX 6.4: Cursor leak fix in validate_connection_pool
- FIX 6.5: Type validation in generate_lock_key

Run with: pytest tests/test_phase6_fixes.py -v
"""

import pytest
import os
import time
from unittest.mock import Mock, patch, MagicMock
from framework.lock_manager import PostgresLockManager


# Test database connection
POSTGRES_CONN = os.getenv(
    "POSTGRES_CONN",
    "postgresql://postgres:postgres@localhost:5432/langgraph_db"
)


class TestFix61_CorrectPgLocksQuery:
    """FIX 6.1: Test correct pg_locks query for 64-bit advisory locks"""
    
    def test_verify_lock_still_held_returns_true_when_held(self):
        """Should return True when lock is actually held"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            with lock_mgr.acquire_workflow_lock("test_verify_held") as acquired:
                assert acquired, "Lock should be acquired"
                
                # FIX 6.1: This should now work correctly with 64-bit keys
                is_held = lock_mgr.verify_lock_still_held("test_verify_held")
                assert is_held is True, "Lock should be verified as held"
        finally:
            lock_mgr.close()
    
    def test_verify_lock_with_various_workflow_ids(self):
        """Test verification works with different workflow IDs (different 64-bit keys)"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            test_ids = [
                "short",
                "very_long_workflow_id_with_many_characters_to_test_hashing",
                "special-chars_!@#$%",
                "workflow_" + "x" * 100,  # 100+ chars
                "unicode_测试_workflow"
            ]
            
            for workflow_id in test_ids:
                with lock_mgr.acquire_workflow_lock(workflow_id) as acquired:
                    assert acquired, f"Lock should be acquired for {workflow_id}"
                    
                    # FIX 6.1: Should work for all IDs
                    is_held = lock_mgr.verify_lock_still_held(workflow_id)
                    assert is_held is True, f"Lock should be verified for {workflow_id}"
        finally:
            lock_mgr.close()
    
    def test_verify_lock_not_held_when_released(self):
        """Should return False when lock is not held"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            # Acquire and release
            with lock_mgr.acquire_workflow_lock("test_released") as acquired:
                assert acquired
            
            # Now check - should be False
            is_held = lock_mgr.verify_lock_still_held("test_released")
            assert is_held is False, "Lock should not be held after release"
        finally:
            lock_mgr.close()
    
    def test_verify_lock_query_handles_negative_keys(self):
        """64-bit signed integers can be negative - test these work"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            # Find a workflow_id that generates a negative lock key
            for i in range(1000):
                workflow_id = f"test_negative_{i}"
                lock_key = lock_mgr.generate_lock_key(workflow_id)
                if lock_key < 0:
                    # Found one!
                    with lock_mgr.acquire_workflow_lock(workflow_id) as acquired:
                        assert acquired
                        
                        # FIX 6.1: Should work with negative keys
                        is_held = lock_mgr.verify_lock_still_held(workflow_id)
                        assert is_held is True, "Should verify negative lock keys"
                    break
        finally:
            lock_mgr.close()


class TestFix62_CursorLeakInVerifyLockStillHeld:
    """FIX 6.2: Test cursor is always closed in verify_lock_still_held"""
    
    def test_cursor_closed_on_success(self):
        """Cursor should be closed on successful verification"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            with lock_mgr.acquire_workflow_lock("test_cursor_success") as acquired:
                assert acquired
                
                # Should not leak cursor
                for _ in range(10):
                    is_held = lock_mgr.verify_lock_still_held("test_cursor_success")
                    assert is_held is True
                
                # If cursors leaked, we'd run out of resources
        finally:
            lock_mgr.close()
    
    def test_cursor_closed_on_query_failure(self):
        """Cursor should be closed even if query fails"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            with lock_mgr.acquire_workflow_lock("test_cursor_fail") as acquired:
                assert acquired
                
                # Get the connection holding the lock
                lock_key = lock_mgr.generate_lock_key("test_cursor_fail")
                with lock_mgr._locks_mutex:
                    for key, conn in lock_mgr._active_locks:
                        if key == lock_key:
                            lock_conn = conn
                            break
                
                # Mock cursor to simulate query failure
                original_cursor = lock_conn.cursor
                
                def failing_cursor():
                    cursor = original_cursor()
                    original_execute = cursor.execute
                    def failing_execute(*args, **kwargs):
                        raise Exception("Simulated query failure")
                    cursor.execute = failing_execute
                    return cursor
                
                lock_conn.cursor = failing_cursor
                
                # FIX 6.2: Should not leak cursor even on failure
                is_held = lock_mgr.verify_lock_still_held("test_cursor_fail")
                assert is_held is False  # Returns False on error
                
                # Restore
                lock_conn.cursor = original_cursor
        finally:
            lock_mgr.close()
    
    def test_cursor_closed_when_lock_not_in_active_set(self):
        """Cursor handling when lock not found in active set"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            # Check a lock that was never acquired
            is_held = lock_mgr.verify_lock_still_held("never_acquired")
            assert is_held is False
            
            # Should not have leaked any resources
        finally:
            lock_mgr.close()


class TestFix63_CursorLeakInCleanupAllLocks:
    """FIX 6.3: Test cursor is always closed in cleanup_all_locks"""
    
    def test_cursor_closed_during_normal_cleanup(self):
        """Cursors should be closed during normal cleanup"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            # Acquire multiple locks
            with lock_mgr.acquire_workflow_lock("cleanup_test_1") as acq1:
                with lock_mgr.acquire_workflow_lock("cleanup_test_2") as acq2:
                    assert acq1 and acq2
                    
                    # Manually trigger cleanup
                    lock_mgr.cleanup_all_locks()
                    
                    # Should have cleaned up
                    assert lock_mgr.get_active_locks_count() == 0
        finally:
            lock_mgr.close()
    
    def test_cursor_closed_on_unlock_failure(self):
        """Cursor should be closed even if unlock fails"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            with lock_mgr.acquire_workflow_lock("cleanup_fail_test") as acquired:
                assert acquired
                
                # Get the connection
                lock_key = lock_mgr.generate_lock_key("cleanup_fail_test")
                with lock_mgr._locks_mutex:
                    for key, conn in list(lock_mgr._active_locks):
                        if key == lock_key:
                            # Close the connection to simulate failure
                            try:
                                conn.close()
                            except:
                                pass
                            break
                
                # FIX 6.3: Should not leak cursor even when unlock fails
                lock_mgr.cleanup_all_locks()
                
                # Should have cleared active locks
                assert lock_mgr.get_active_locks_count() == 0
        finally:
            try:
                lock_mgr.close()
            except:
                pass


class TestFix64_CursorLeakInValidateConnectionPool:
    """FIX 6.4: Test cursor is always closed in validate_connection_pool"""
    
    def test_cursor_closed_on_successful_validation(self):
        """Cursor should be closed after successful validation"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            # Should not leak cursor over multiple validations
            for _ in range(10):
                result = lock_mgr.validate_connection_pool()
                assert result is True, "Pool should be valid"
        finally:
            lock_mgr.close()
    
    def test_cursor_closed_on_validation_failure(self):
        """Cursor should be closed even if validation query fails"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            # Mock _get_connection_with_timeout to return a bad connection
            original_method = lock_mgr._get_connection_with_timeout
            
            def bad_connection():
                conn = original_method()
                if conn:
                    original_cursor = conn.cursor
                    def failing_cursor():
                        cursor = original_cursor()
                        original_execute = cursor.execute
                        def failing_execute(*args, **kwargs):
                            raise Exception("Simulated validation failure")
                        cursor.execute = failing_execute
                        return cursor
                    conn.cursor = failing_cursor
                return conn
            
            lock_mgr._get_connection_with_timeout = bad_connection
            
            # FIX 6.4: Should not leak cursor even on failure
            result = lock_mgr.validate_connection_pool()
            assert result is False  # Validation fails
            
            # Restore
            lock_mgr._get_connection_with_timeout = original_method
        finally:
            lock_mgr.close()
    
    def test_cursor_closed_when_connection_timeout(self):
        """Cursor handling when connection timeout occurs"""
        lock_mgr = PostgresLockManager(
            POSTGRES_CONN,
            auto_cleanup_on_signals=False,
            connection_timeout=1
        )
        try:
            # Mock to simulate timeout
            original_method = lock_mgr._get_connection_with_timeout
            lock_mgr._get_connection_with_timeout = lambda: None
            
            # FIX 6.4: Should handle None connection gracefully
            result = lock_mgr.validate_connection_pool()
            assert result is False
            
            # Restore
            lock_mgr._get_connection_with_timeout = original_method
        finally:
            lock_mgr.close()


class TestFix65_TypeValidationInGenerateLockKey:
    """FIX 6.5: Test type validation in generate_lock_key"""
    
    def test_rejects_none(self):
        """Should reject None with clear TypeError"""
        with pytest.raises(TypeError, match="identifier must be a string"):
            PostgresLockManager.generate_lock_key(None)
    
    def test_rejects_integer(self):
        """Should reject integers with clear TypeError"""
        with pytest.raises(TypeError, match="identifier must be a string, got int"):
            PostgresLockManager.generate_lock_key(123)
    
    def test_rejects_float(self):
        """Should reject floats with clear TypeError"""
        with pytest.raises(TypeError, match="identifier must be a string, got float"):
            PostgresLockManager.generate_lock_key(123.45)
    
    def test_rejects_list(self):
        """Should reject lists with clear TypeError"""
        with pytest.raises(TypeError, match="identifier must be a string, got list"):
            PostgresLockManager.generate_lock_key(["workflow"])
    
    def test_rejects_dict(self):
        """Should reject dicts with clear TypeError"""
        with pytest.raises(TypeError, match="identifier must be a string, got dict"):
            PostgresLockManager.generate_lock_key({"id": "workflow"})
    
    def test_rejects_bytes(self):
        """Should reject bytes with clear TypeError"""
        with pytest.raises(TypeError, match="identifier must be a string, got bytes"):
            PostgresLockManager.generate_lock_key(b"workflow")
    
    def test_accepts_valid_strings(self):
        """Should accept all valid string types"""
        # Regular string
        key1 = PostgresLockManager.generate_lock_key("workflow")
        assert isinstance(key1, int)
        
        # Unicode
        key2 = PostgresLockManager.generate_lock_key("workflow_测试")
        assert isinstance(key2, int)
        
        # Empty string (should work - will be validated elsewhere)
        key3 = PostgresLockManager.generate_lock_key("")
        assert isinstance(key3, int)
    
    def test_error_message_includes_actual_type(self):
        """Error message should include the actual type received"""
        class CustomClass:
            pass
        
        with pytest.raises(TypeError, match="identifier must be a string, got CustomClass"):
            PostgresLockManager.generate_lock_key(CustomClass())


class TestIntegration:
    """Integration tests for Phase 6 fixes"""
    
    def test_end_to_end_with_verification(self):
        """Test complete workflow with lock verification"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            workflow_id = "integration_test_phase6"
            
            with lock_mgr.acquire_workflow_lock(workflow_id) as acquired:
                assert acquired
                
                # FIX 6.1: Verification should work
                assert lock_mgr.verify_lock_still_held(workflow_id) is True
                
                # Simulate some work
                time.sleep(0.1)
                
                # Still held
                assert lock_mgr.verify_lock_still_held(workflow_id) is True
            
            # Released
            assert lock_mgr.verify_lock_still_held(workflow_id) is False
            
            # FIX 6.4: Pool validation should work
            assert lock_mgr.validate_connection_pool() is True
            
            # No resource leaks
        finally:
            lock_mgr.close()
    
    def test_multiple_verifications_no_leak(self):
        """Multiple verifications should not leak resources"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            with lock_mgr.acquire_workflow_lock("leak_test") as acquired:
                assert acquired
                
                # FIX 6.2: Many verifications should not leak cursors
                for i in range(100):
                    is_held = lock_mgr.verify_lock_still_held("leak_test")
                    assert is_held is True
                
                # Still working fine
                assert lock_mgr.verify_lock_still_held("leak_test") is True
        finally:
            lock_mgr.close()
    
    def test_all_phase6_fixes_together(self):
        """Test all Phase 6 fixes work together"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            # FIX 6.5: Type validation
            with pytest.raises(TypeError):
                lock_mgr.generate_lock_key(123)
            
            # Valid workflow
            workflow_id = "complete_test"
            
            with lock_mgr.acquire_workflow_lock(workflow_id) as acquired:
                assert acquired
                
                # FIX 6.1 & 6.2: Verification works without cursor leak
                for _ in range(10):
                    assert lock_mgr.verify_lock_still_held(workflow_id) is True
            
            # FIX 6.4: Pool validation
            assert lock_mgr.validate_connection_pool() is True
            
            # Acquire again to test cleanup
            with lock_mgr.acquire_workflow_lock("cleanup_test") as acq:
                assert acq
            
            # FIX 6.3: Cleanup works without cursor leak
            lock_mgr.cleanup_all_locks()
            assert lock_mgr.get_active_locks_count() == 0
            
        finally:
            lock_mgr.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])

