# Project Structure

```
langgraph-postgres-durability-checker/
│
├── README.md                          # Comprehensive documentation
├── QUICKSTART.md                      # 5-minute quick start guide
├── PROJECT_STRUCTURE.md               # This file
├── requirements.txt                   # Python dependencies
├── setup.sql                          # Database setup script
├── .gitignore                         # Git ignore rules
├── .env.example                       # Environment variables template
│
├── framework/                         # 🔧 Pluggable Locking Framework
│   ├── __init__.py                   # Framework exports
│   ├── lock_manager.py               # PostgresLockManager (core component)
│   └── workflow_executor.py          # Decorators, mixins, and executor
│
├── workflows/                         # 📊 Sample LangGraph Workflows
│   ├── __init__.py                   # Workflow exports
│   └── data_processing_workflow.py   # Sample workflow with checkpoints
│
├── examples/                          # 🎯 Integration Examples
│   ├── __init__.py
│   ├── basic_usage.py                # Context manager pattern
│   ├── decorator_usage.py            # Decorator pattern
│   └── mixin_usage.py                # Mixin pattern
│
└── tests/                             # 🧪 Tests
    ├── __init__.py
    └── test_concurrent_execution.py  # Concurrent execution tests
```

## Component Overview

### Framework Components (Pluggable)

#### `framework/lock_manager.py`
- **PostgresLockManager**: Core lock manager with connection pooling
- Thread-safe operations
- Signal handlers for cleanup
- Context manager support
- Advisory lock operations

**Key Features**:
- ✅ Guaranteed lock cleanup (context managers + finally blocks)
- ✅ Connection pooling for efficiency
- ✅ Signal handlers (SIGTERM, SIGINT)
- ✅ Thread-safe lock tracking
- ✅ Emergency cleanup methods

#### `framework/workflow_executor.py`
- **WorkflowExecutor**: High-level executor class
- **@with_workflow_lock**: Decorator for functions
- **LockableWorkflowMixin**: Mixin for classes

**Integration Patterns**:
1. Direct API (context manager)
2. Decorator pattern
3. Mixin pattern
4. Executor pattern

### Workflows

#### `workflows/data_processing_workflow.py`
Sample 4-step workflow demonstrating:
- State management with TypedDict
- PostgreSQL checkpointing
- Step-by-step execution
- Resume capability
- Error handling

**Steps**:
1. Validate Data
2. Transform Data
3. Enrich Data
4. Save Results

### Examples

#### `examples/basic_usage.py`
Shows the simplest integration:
- Create lock manager
- Acquire lock with context manager
- Execute workflow
- Automatic cleanup

#### `examples/decorator_usage.py`
Demonstrates decorator pattern:
- `@with_workflow_lock` decorator
- Custom workflow IDs
- Fail-fast mode
- Multiple decorated functions

#### `examples/mixin_usage.py`
Demonstrates mixin pattern:
- Class-based workflows
- `LockableWorkflowMixin` inheritance
- Lock status checking
- Method-level locking

### Tests

#### `tests/test_concurrent_execution.py`
Comprehensive test suite:
- Launches 5 concurrent processes
- Verifies only 1 acquires lock
- Tests lock release
- Sequential execution test
- Full result analysis

## How Components Interact

```
┌─────────────────────────────────────────────────────────┐
│  Application Code                                       │
│  (Your workflows)                                       │
└──────────────────┬──────────────────────────────────────┘
                   │
                   │ Choose Integration Pattern
                   │
        ┌──────────┴──────────┬──────────┬──────────┐
        │                     │          │          │
        ▼                     ▼          ▼          ▼
┌───────────────┐    ┌──────────┐  ┌────────┐  ┌─────────┐
│ Context Mgr   │    │Decorator │  │ Mixin  │  │Executor │
│ (Direct API)  │    │ Pattern  │  │Pattern │  │Pattern  │
└───────┬───────┘    └────┬─────┘  └───┬────┘  └────┬────┘
        │                 │            │           │
        └─────────────────┴────────────┴───────────┘
                          │
                          ▼
              ┌─────────────────────┐
              │ PostgresLockManager │
              │  (Core Component)   │
              └──────────┬──────────┘
                         │
                         ▼
              ┌─────────────────────┐
              │  PostgreSQL Server  │
              │  • Advisory Locks   │
              │  • Checkpoints      │
              └─────────────────────┘
```

## Design Principles

### 1. Pluggable Architecture
- Framework components are **decoupled** from workflows
- No tight coupling to LangGraph
- Can be used with any workflow system

### 2. Multiple Integration Patterns
- Choose the pattern that fits your use case
- All patterns use the same core lock manager
- Consistent behavior across patterns

### 3. Safety First
- Context managers guarantee cleanup
- Signal handlers for graceful shutdown
- Connection pooling prevents leaks
- Thread-safe operations

### 4. Production Ready
- Comprehensive logging
- Error handling at every level
- Connection pooling
- High availability support

## Usage Patterns by Use Case

| Use Case | Recommended Pattern | Example |
|----------|-------------------|---------|
| Simple workflows | Context Manager | `basic_usage.py` |
| Function-based workflows | Decorator | `decorator_usage.py` |
| Class-based workflows | Mixin | `mixin_usage.py` |
| Dynamic workflow execution | Executor | `workflow_executor.py` |
| Maximum control | Direct API | All examples |

## File Sizes (Approximate)

- `lock_manager.py`: ~350 lines
- `workflow_executor.py`: ~280 lines  
- `data_processing_workflow.py`: ~220 lines
- `test_concurrent_execution.py`: ~280 lines
- Each example: ~100-150 lines
- README.md: ~600 lines

**Total LOC**: ~1,800 lines of well-documented code

## Key Design Decisions

### Why PostgreSQL Advisory Locks?
- ✅ Database-level coordination
- ✅ Works across multiple app instances
- ✅ Automatic cleanup on connection close
- ✅ Lightweight (no table locking)
- ✅ Built into PostgreSQL

### Why Connection Pooling?
- ✅ Efficient resource usage
- ✅ Prevents connection exhaustion
- ✅ Better performance under load
- ✅ Configurable pool size

### Why Multiple Patterns?
- ✅ Flexibility for different use cases
- ✅ Easy migration from existing code
- ✅ Choose appropriate abstraction level
- ✅ Framework-agnostic design

### Why Not Redis/Zookeeper?
- PostgreSQL is already required for checkpoints
- No additional infrastructure needed
- Simpler deployment
- Built-in lock support

## Extension Points

You can extend this framework by:

1. **Custom Lock Strategies**
   - Implement different lock algorithms
   - Add distributed lock support
   - Integrate with other lock systems

2. **Monitoring & Metrics**
   - Add Prometheus metrics
   - Track lock wait times
   - Monitor lock contention

3. **Advanced Features**
   - Lock priority queues
   - Lock lease renewal
   - Deadlock detection

4. **Integration**
   - Celery task integration
   - FastAPI middleware
   - Django integration

## Questions?

See the main [README.md](README.md) for complete documentation!

