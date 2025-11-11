"""
Tests for Phase 7 Fixes: API Consistency & Developer Experience

Tests cover:
- FIX 7.1: timeout_seconds in decorator and WorkflowExecutor
- FIX 7.2: lock_manager validation in all components
- FIX 7.3: on_locked parameter in mixin (replaces fail_if_locked)
- FIX 7.4: Cursor pattern consistency
- FIX 7.5: timeout_seconds in mixin's acquire_lock
- FIX 7.6: Type preservation in decorator (Python 3.10+)
- FIX 7.7: on_locked support in mixin execute_with_lock

Run with: pytest tests/test_phase7_fixes.py -v
"""

import pytest
import os
import time
import sys
from framework.lock_manager import PostgresLockManager
from framework.workflow_executor import (
    WorkflowExecutor,
    with_workflow_lock,
    LockableWorkflowMixin,
    WorkflowAlreadyRunningError
)


# Test database connection
POSTGRES_CONN = os.getenv(
    "POSTGRES_CONN",
    "postgresql://postgres:postgres@localhost:5432/langgraph_db"
)


class TestFix71_TimeoutInDecoratorAndExecutor:
    """FIX 7.1: Test timeout_seconds parameter in decorator and WorkflowExecutor"""
    
    def test_decorator_with_timeout(self):
        """Decorator should support timeout_seconds parameter"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            @with_workflow_lock(lock_mgr, timeout_seconds=2)
            def test_func():
                return "success"
            
            result = test_func()
            assert result == "success"
        finally:
            lock_mgr.close()
    
    def test_decorator_timeout_expires(self):
        """Decorator should handle timeout expiration"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            call_count = []
            
            @with_workflow_lock(lock_mgr, workflow_id="timeout_test", timeout_seconds=1, blocking=True, on_locked="return_none")
            def test_func():
                call_count.append(1)
                return "success"
            
            # First call acquires lock
            with lock_mgr.acquire_workflow_lock("timeout_test"):
                # Second call should timeout and return None
                result = test_func()
                assert result is None
                assert len(call_count) == 0  # Function not called
        finally:
            lock_mgr.close()
    
    def test_executor_with_timeout(self):
        """WorkflowExecutor should support timeout_seconds parameter"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            executor = WorkflowExecutor(lock_mgr)
            
            def test_func():
                return "success"
            
            result = executor.execute(
                "test_workflow",
                test_func,
                timeout_seconds=2
            )
            assert result == "success"
        finally:
            lock_mgr.close()
    
    def test_executor_timeout_with_return_none(self):
        """WorkflowExecutor timeout should respect on_locked mode"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            executor = WorkflowExecutor(lock_mgr, on_locked="return_none")
            
            def test_func():
                return "success"
            
            # Hold lock
            with lock_mgr.acquire_workflow_lock("executor_timeout"):
                result = executor.execute(
                    "executor_timeout",
                    test_func,
                    blocking=True,
                    timeout_seconds=1
                )
                assert result is None
        finally:
            lock_mgr.close()


class TestFix72_LockManagerValidation:
    """FIX 7.2: Test lock_manager validation in all components"""
    
    def test_executor_rejects_none_lock_manager(self):
        """WorkflowExecutor should reject None lock_manager"""
        with pytest.raises(TypeError, match="lock_manager cannot be None"):
            WorkflowExecutor(None)
    
    def test_executor_rejects_invalid_type(self):
        """WorkflowExecutor should reject non-PostgresLockManager types"""
        with pytest.raises(TypeError, match="must be a PostgresLockManager instance"):
            WorkflowExecutor("not_a_lock_manager")
    
    def test_executor_rejects_closed_manager(self):
        """WorkflowExecutor should reject closed lock manager"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        lock_mgr.close()
        
        with pytest.raises(RuntimeError, match="lock_manager has been closed"):
            WorkflowExecutor(lock_mgr)
    
    def test_decorator_rejects_none_lock_manager(self):
        """Decorator should reject None lock_manager"""
        with pytest.raises(TypeError, match="lock_manager cannot be None"):
            @with_workflow_lock(None)
            def test_func():
                pass
    
    def test_decorator_rejects_invalid_type(self):
        """Decorator should reject non-PostgresLockManager types"""
        with pytest.raises(TypeError, match="must be a PostgresLockManager instance"):
            @with_workflow_lock("invalid")
            def test_func():
                pass
    
    def test_decorator_rejects_closed_manager(self):
        """Decorator should reject closed lock manager"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        lock_mgr.close()
        
        with pytest.raises(RuntimeError, match="lock_manager has been closed"):
            @with_workflow_lock(lock_mgr)
            def test_func():
                pass
    
    def test_mixin_rejects_none_lock_manager(self):
        """Mixin should reject None lock_manager"""
        class TestWorkflow(LockableWorkflowMixin):
            pass
        
        wf = TestWorkflow()
        with pytest.raises(TypeError, match="lock_manager cannot be None"):
            wf.setup_locking(None)
    
    def test_mixin_rejects_invalid_type(self):
        """Mixin should reject non-PostgresLockManager types"""
        class TestWorkflow(LockableWorkflowMixin):
            pass
        
        wf = TestWorkflow()
        with pytest.raises(TypeError, match="must be a PostgresLockManager instance"):
            wf.setup_locking("invalid")
    
    def test_mixin_rejects_closed_manager(self):
        """Mixin should reject closed lock manager"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        lock_mgr.close()
        
        class TestWorkflow(LockableWorkflowMixin):
            pass
        
        wf = TestWorkflow()
        with pytest.raises(RuntimeError, match="lock_manager has been closed"):
            wf.setup_locking(lock_mgr)


class TestFix73_MixinOnLockedParameter:
    """FIX 7.3: Test on_locked parameter in mixin (replaces fail_if_locked)"""
    
    def test_mixin_execute_with_on_locked_raise(self):
        """Mixin should support on_locked='raise'"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            class TestWorkflow(LockableWorkflowMixin):
                pass
            
            wf = TestWorkflow()
            wf.setup_locking(lock_mgr)
            
            def test_func():
                return "success"
            
            # Hold lock
            with lock_mgr.acquire_workflow_lock("TestWorkflow"):
                with pytest.raises(WorkflowAlreadyRunningError):
                    wf.execute_with_lock(test_func, on_locked="raise")
        finally:
            lock_mgr.close()
    
    def test_mixin_execute_with_on_locked_return_none(self):
        """Mixin should support on_locked='return_none'"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            class TestWorkflow(LockableWorkflowMixin):
                pass
            
            wf = TestWorkflow()
            wf.setup_locking(lock_mgr)
            
            def test_func():
                return "success"
            
            # Hold lock
            with lock_mgr.acquire_workflow_lock("TestWorkflow"):
                result = wf.execute_with_lock(test_func, on_locked="return_none")
                assert result is None
        finally:
            lock_mgr.close()
    
    def test_mixin_execute_with_on_locked_return_dict(self):
        """Mixin should support on_locked='return_dict' (default for backward compat)"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            class TestWorkflow(LockableWorkflowMixin):
                pass
            
            wf = TestWorkflow()
            wf.setup_locking(lock_mgr)
            
            def test_func():
                return "success"
            
            # Hold lock
            with lock_mgr.acquire_workflow_lock("TestWorkflow"):
                # Default is return_dict
                result = wf.execute_with_lock(test_func)
                assert isinstance(result, dict)
                assert result["status"] == "already_running"
        finally:
            lock_mgr.close()
    
    def test_mixin_rejects_invalid_on_locked(self):
        """Mixin should reject invalid on_locked values"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            class TestWorkflow(LockableWorkflowMixin):
                pass
            
            wf = TestWorkflow()
            wf.setup_locking(lock_mgr)
            
            def test_func():
                return "success"
            
            with pytest.raises(ValueError, match="Invalid on_locked value"):
                wf.execute_with_lock(test_func, on_locked="invalid_mode")
        finally:
            lock_mgr.close()


class TestFix75_MixinTimeoutParameter:
    """FIX 7.5: Test timeout_seconds in mixin's acquire_lock"""
    
    def test_mixin_acquire_lock_with_timeout(self):
        """Mixin's acquire_lock should support timeout_seconds"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            class TestWorkflow(LockableWorkflowMixin):
                pass
            
            wf = TestWorkflow()
            wf.setup_locking(lock_mgr, "mixin_timeout_test")
            
            with wf.acquire_lock(timeout_seconds=2) as acquired:
                assert acquired is True
        finally:
            lock_mgr.close()
    
    def test_mixin_execute_with_lock_timeout(self):
        """Mixin's execute_with_lock should support timeout_seconds"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            class TestWorkflow(LockableWorkflowMixin):
                pass
            
            wf = TestWorkflow()
            wf.setup_locking(lock_mgr, "mixin_exec_timeout")
            
            def test_func():
                return "success"
            
            # Hold lock
            with lock_mgr.acquire_workflow_lock("mixin_exec_timeout"):
                result = wf.execute_with_lock(
                    test_func,
                    blocking=True,
                    timeout_seconds=1,
                    on_locked="return_none"
                )
                assert result is None
        finally:
            lock_mgr.close()


class TestFix76_TypePreservation:
    """FIX 7.6: Test type preservation in decorator (Python 3.10+)"""
    
    @pytest.mark.skipif(sys.version_info < (3, 10), reason="Requires Python 3.10+")
    def test_decorator_preserves_return_type(self):
        """Decorator should preserve function return type in Python 3.10+"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            @with_workflow_lock(lock_mgr, on_locked="raise")
            def typed_func(x: int) -> dict:
                return {"result": x * 2}
            
            result = typed_func(5)
            assert result == {"result": 10}
            
            # Type checkers should see this as dict, not Any
            # (Can't test programmatically, but manually verify with mypy/pyright)
        finally:
            lock_mgr.close()
    
    def test_decorator_works_on_older_python(self):
        """Decorator should work on Python < 3.10 without type preservation"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            @with_workflow_lock(lock_mgr)
            def test_func():
                return "success"
            
            result = test_func()
            assert result == "success"
        finally:
            lock_mgr.close()


class TestIntegration:
    """Integration tests for all Phase 7 fixes together"""
    
    def test_all_components_with_new_features(self):
        """Test all Phase 7 features working together"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            # Test WorkflowExecutor with timeout
            executor = WorkflowExecutor(lock_mgr, on_locked="return_none")
            
            def exec_func():
                return "executor_result"
            
            result1 = executor.execute(
                "integration_test",
                exec_func,
                timeout_seconds=2
            )
            assert result1 == "executor_result"
            
            # Test decorator with timeout
            @with_workflow_lock(lock_mgr, timeout_seconds=2, on_locked="return_none")
            def decorator_func():
                return "decorator_result"
            
            result2 = decorator_func()
            assert result2 == "decorator_result"
            
            # Test mixin with all new features
            class TestWorkflow(LockableWorkflowMixin):
                pass
            
            wf = TestWorkflow()
            wf.setup_locking(lock_mgr, "integration_mixin")
            
            def mixin_func():
                return "mixin_result"
            
            result3 = wf.execute_with_lock(
                mixin_func,
                timeout_seconds=2,
                on_locked="return_none"
            )
            assert result3 == "mixin_result"
            
        finally:
            lock_mgr.close()
    
    def test_validation_prevents_late_errors(self):
        """Test that validation catches errors at initialization, not execution"""
        # This should fail immediately
        with pytest.raises(TypeError):
            WorkflowExecutor(None)
        
        # Not at execution time
        # (The old behavior would have been: executor = WorkflowExecutor(None)
        #  then AttributeError during execute())
    
    def test_api_consistency_across_components(self):
        """Test that all components have consistent APIs"""
        lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
        try:
            # All components should support:
            # - timeout_seconds parameter
            # - on_locked parameter (where applicable)
            # - Same validation rules
            
            # WorkflowExecutor
            executor = WorkflowExecutor(lock_mgr, on_locked="return_none")
            assert executor.on_locked == "return_none"
            
            # Decorator (validated at decoration time)
            @with_workflow_lock(lock_mgr, timeout_seconds=5, on_locked="raise")
            def func1():
                return "test"
            
            # Mixin
            class TestWorkflow(LockableWorkflowMixin):
                pass
            
            wf = TestWorkflow()
            wf.setup_locking(lock_mgr)
            
            # All should work with timeout_seconds
            result1 = executor.execute("test1", lambda: "r1", timeout_seconds=5)
            result2 = func1()
            
            with wf.acquire_lock(timeout_seconds=5) as acquired:
                assert acquired
            
            assert result1 == "r1"
            assert result2 == "test"
            
        finally:
            lock_mgr.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])

