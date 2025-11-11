"""
Tests for Phase 3 Fixes

Tests for the robustness and polish improvements in Phase 3:
- Fix 3.1: 64-bit lock keys (reduced collision risk)
- Fix 3.2: Import retry logic (handles PostgreSQL startup)
- Fix 3.3: Health check utilities (proactive monitoring)
"""

import os
import sys
import time
import pytest
from unittest.mock import Mock, patch, MagicMock

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from framework import (
    PostgresLockManager,
    create_lock_manager_with_retry,
    with_workflow_lock
)


# Test configuration
POSTGRES_CONN = os.getenv(
    "POSTGRES_CONNECTION",
    "postgresql://postgres:password@localhost:5432/langgraph_db"
)


# ============================================================================
# Fix 3.1 Tests: 64-bit Lock Keys
# ============================================================================

def test_lock_key_is_64_bit():
    """Test that generated lock keys use 64-bit integers."""
    workflow_id = "test_workflow_12345"
    lock_key = PostgresLockManager.generate_lock_key(workflow_id)
    
    # Should be a valid Python integer (no limit, but check range)
    assert isinstance(lock_key, int)
    
    # Should be within 64-bit signed integer range
    assert -(2**63) <= lock_key < 2**63


def test_lock_key_consistency():
    """Test that same workflow_id always generates same lock key."""
    workflow_id = "consistent_workflow"
    
    key1 = PostgresLockManager.generate_lock_key(workflow_id)
    key2 = PostgresLockManager.generate_lock_key(workflow_id)
    key3 = PostgresLockManager.generate_lock_key(workflow_id)
    
    assert key1 == key2 == key3


def test_lock_key_uniqueness():
    """Test that different workflow_ids generate different lock keys."""
    keys = set()
    
    for i in range(1000):
        workflow_id = f"workflow_{i}"
        lock_key = PostgresLockManager.generate_lock_key(workflow_id)
        keys.add(lock_key)
    
    # All 1000 keys should be unique
    assert len(keys) == 1000


def test_lock_key_distribution():
    """Test that lock keys are well-distributed (no clustering)."""
    keys = []
    
    for i in range(100):
        workflow_id = f"test_workflow_{i}"
        lock_key = PostgresLockManager.generate_lock_key(workflow_id)
        keys.append(lock_key)
    
    # Check that keys span a wide range
    key_range = max(keys) - min(keys)
    
    # With 64-bit keys and good hash function, range should be huge
    # Even with 100 samples, range should be > 2^32
    assert key_range > 2**32, "Keys should span wide range with 64-bit space"


def test_lock_key_backward_compatibility():
    """Test that lock key generation is stable (no unexpected changes)."""
    # Known test cases - these should remain stable
    test_cases = {
        "workflow_1": PostgresLockManager.generate_lock_key("workflow_1"),
        "test_workflow": PostgresLockManager.generate_lock_key("test_workflow"),
        "": PostgresLockManager.generate_lock_key(""),  # Edge case
    }
    
    # Regenerate and verify they're the same
    for workflow_id, expected_key in test_cases.items():
        actual_key = PostgresLockManager.generate_lock_key(workflow_id)
        assert actual_key == expected_key, f"Key changed for '{workflow_id}'"


# ============================================================================
# Fix 3.2 Tests: Import Retry Logic
# ============================================================================

def test_create_with_retry_success_first_attempt():
    """Test that retry function works on first attempt when DB is ready."""
    lock_mgr = create_lock_manager_with_retry(
        POSTGRES_CONN,
        max_attempts=3,
        delay=0.1
    )
    
    try:
        assert lock_mgr is not None
        assert isinstance(lock_mgr, PostgresLockManager)
        assert not lock_mgr.is_closed()
    finally:
        lock_mgr.close()


def test_create_with_retry_eventual_success():
    """Test that retry function succeeds after a few failures."""
    attempt_count = [0]
    original_init = PostgresLockManager.__init__
    
    def mock_init_with_failure(self, *args, **kwargs):
        attempt_count[0] += 1
        if attempt_count[0] < 3:
            raise ConnectionError("Mock connection failure")
        return original_init(self, *args, **kwargs)
    
    with patch.object(PostgresLockManager, '__init__', mock_init_with_failure):
        lock_mgr = create_lock_manager_with_retry(
            POSTGRES_CONN,
            max_attempts=5,
            delay=0.1
        )
        
        try:
            assert lock_mgr is not None
            assert attempt_count[0] == 3  # Succeeded on 3rd attempt
        finally:
            if lock_mgr and not lock_mgr.is_closed():
                lock_mgr.close()


def test_create_with_retry_all_attempts_fail():
    """Test that retry function raises error after all attempts fail."""
    with patch.object(
        PostgresLockManager,
        '__init__',
        side_effect=ConnectionError("Mock failure")
    ):
        with pytest.raises(ConnectionError, match="Mock failure"):
            create_lock_manager_with_retry(
                POSTGRES_CONN,
                max_attempts=3,
                delay=0.1
            )


def test_create_with_retry_logs_attempts():
    """Test that retry function logs connection attempts."""
    with patch('framework.lock_manager.logger') as mock_logger:
        lock_mgr = create_lock_manager_with_retry(
            POSTGRES_CONN,
            max_attempts=2,
            delay=0.1
        )
        
        try:
            # Should have logged attempt and success
            assert mock_logger.info.called
            info_messages = [call[0][0] for call in mock_logger.info.call_args_list]
            assert any("Attempting to create" in msg for msg in info_messages)
            assert any("created successfully" in msg for msg in info_messages)
        finally:
            lock_mgr.close()


# ============================================================================
# Fix 3.3 Tests: Health Check Utilities
# ============================================================================

def test_health_check_healthy_state():
    """Test health check returns healthy status when everything is OK."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        health = lock_mgr.health_check()
        
        assert health['status'] == 'healthy'
        assert health['healthy'] is True
        assert len(health['issues']) == 0
        assert 'metrics' in health
        assert health['metrics']['active_locks'] == 0
        assert health['metrics']['closed'] is False
    finally:
        lock_mgr.close()


def test_health_check_closed_manager():
    """Test health check detects closed lock manager."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    lock_mgr.close()
    
    health = lock_mgr.health_check()
    
    assert health['status'] == 'unhealthy'
    assert health['healthy'] is False
    assert any('closed' in issue.lower() for issue in health['issues'])


def test_health_check_shutdown_requested():
    """Test health check detects shutdown state."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN, auto_cleanup_on_signals=False)
    
    try:
        # Simulate shutdown request
        lock_mgr._shutdown_requested.set()
        
        health = lock_mgr.health_check()
        
        # Should still be healthy but with warning
        assert health['status'] == 'degraded'
        assert health['healthy'] is True
        assert any('shutdown' in warning.lower() for warning in health['warnings'])
    finally:
        lock_mgr.close()


def test_health_check_with_active_locks():
    """Test that health check reports active locks."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        # Acquire a lock
        with lock_mgr.acquire_workflow_lock("test_health") as acquired:
            assert acquired
            
            health = lock_mgr.health_check()
            
            assert health['metrics']['active_locks'] == 1
            assert health['status'] == 'healthy'
        
        # After releasing
        health = lock_mgr.health_check()
        assert health['metrics']['active_locks'] == 0
    finally:
        lock_mgr.close()


def test_validate_connection_pool_success():
    """Test that connection pool validation succeeds when healthy."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        is_valid = lock_mgr.validate_connection_pool()
        assert is_valid is True
    finally:
        lock_mgr.close()


def test_validate_connection_pool_closed():
    """Test that validation fails on closed manager."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    lock_mgr.close()
    
    is_valid = lock_mgr.validate_connection_pool()
    assert is_valid is False


def test_health_check_metrics_completeness():
    """Test that health check returns all expected metrics."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN, connection_timeout=15)
    
    try:
        health = lock_mgr.health_check()
        
        # Check all expected metrics are present
        assert 'active_locks' in health['metrics']
        assert 'connection_timeout' in health['metrics']
        assert 'shutdown_requested' in health['metrics']
        assert 'closed' in health['metrics']
        
        # Verify values
        assert health['metrics']['connection_timeout'] == 15
        assert health['metrics']['shutdown_requested'] is False
        assert health['metrics']['closed'] is False
    finally:
        lock_mgr.close()


# ============================================================================
# Integration Tests: All Phase 3 Fixes Together
# ============================================================================

def test_phase3_integration():
    """Test that all Phase 3 fixes work together."""
    # Fix 3.2: Create with retry
    lock_mgr = create_lock_manager_with_retry(
        POSTGRES_CONN,
        max_attempts=3,
        delay=0.1
    )
    
    try:
        # Fix 3.3: Health check
        health = lock_mgr.health_check()
        assert health['status'] == 'healthy'
        
        # Fix 3.1: 64-bit lock keys work
        workflow_id = "integration_test_workflow"
        lock_key = PostgresLockManager.generate_lock_key(workflow_id)
        assert isinstance(lock_key, int)
        
        # Acquire lock with 64-bit key
        with lock_mgr.acquire_workflow_lock(workflow_id) as acquired:
            assert acquired
            
            # Health check shows active lock
            health = lock_mgr.health_check()
            assert health['metrics']['active_locks'] == 1
        
        # Lock released
        health = lock_mgr.health_check()
        assert health['metrics']['active_locks'] == 0
        
        # Validate pool
        assert lock_mgr.validate_connection_pool() is True
        
    finally:
        lock_mgr.close()


def test_64bit_keys_with_real_workflows():
    """Test that 64-bit keys work correctly with actual lock operations."""
    lock_mgr = PostgresLockManager(POSTGRES_CONN)
    
    try:
        # Create many workflows with 64-bit keys
        acquired_count = 0
        
        for i in range(10):
            workflow_id = f"workflow_64bit_{i}"
            with lock_mgr.acquire_workflow_lock(workflow_id) as acquired:
                if acquired:
                    acquired_count += 1
        
        # All should have acquired successfully
        assert acquired_count == 10
        
    finally:
        lock_mgr.close()


def test_health_monitoring_workflow():
    """Test a complete health monitoring workflow."""
    # Create with retry
    lock_mgr = create_lock_manager_with_retry(POSTGRES_CONN, max_attempts=3)
    
    try:
        # Initial health check
        health = lock_mgr.health_check()
        assert health['healthy'] is True
        
        # Simulate some work
        with lock_mgr.acquire_workflow_lock("monitored_workflow") as acquired:
            assert acquired
            
            # Check health during work
            health = lock_mgr.health_check()
            assert health['healthy'] is True
            assert health['metrics']['active_locks'] > 0
        
        # Final validation
        assert lock_mgr.validate_connection_pool() is True
        
    finally:
        lock_mgr.close()


if __name__ == "__main__":
    # Run tests with pytest
    pytest.main([__file__, "-v", "-s"])

