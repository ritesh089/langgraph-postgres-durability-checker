# Quick Start Guide

**Version 1.0.0** - Simplified & Powerful

Get up and running with LangGraph PostgreSQL durability checker in 5 minutes!

## 1. Install Dependencies

```bash
pip install -r requirements.txt
```

## 2. Setup PostgreSQL

```bash
# Option A: Use existing PostgreSQL
psql -U postgres -f setup.sql

# Option B: Use Docker
docker run -d \
  --name postgres-langgraph \
  -e POSTGRES_PASSWORD=password \
  -e POSTGRES_DB=langgraph_db \
  -p 5432:5432 \
  postgres:15

# Wait a few seconds for PostgreSQL to start, then create tables
docker exec -i postgres-langgraph psql -U postgres -d langgraph_db < setup.sql
```

## 3. Configure Environment

Create a `.env` file (or set environment variable):

```bash
export POSTGRES_CONNECTION="postgresql://postgres:password@localhost:5432/langgraph_db"
```

## 4. Resume a Failed Workflow (NEW in v1.0.0!)

If a workflow fails mid-execution, resume it with one function call:

```python
from framework import resume_workflow

# Simple - just pass workflow_id!
result = resume_workflow(
    workflow_id="my_workflow_123",
    postgres_conn=POSTGRES_CONN
)

# Or with custom executor for your workflow
result = resume_workflow(
    workflow_id="my_workflow_123",
    postgres_conn=POSTGRES_CONN,
    workflow_executor=lambda wf_id: my_workflow(wf_id, resume=True)
)

if result['status'] == 'success':
    print("✅ Resumed successfully!")
```

**Try it:**
```bash
python examples/simple_resume_example.py
```

Lock protection is automatic. Multi-instance safe. Zero complexity.

---

## 5. Run Your First Example

```bash
python examples/basic_usage.py
```

You should see:
```
✓ Lock acquired! Starting workflow execution...
✓ Step 1: Data validated
✓ Step 2: Data transformed
✓ Step 3: Data enriched
✓ Step 4: Results saved successfully
```

## 5. Test Concurrent Execution

Open two terminals and run the same command in both:

**Terminal 1:**
```bash
python examples/basic_usage.py
```

**Terminal 2 (immediately after):**
```bash
python examples/basic_usage.py
```

Terminal 2 should show:
```
⏳ Could not acquire lock - workflow is already running
```

This proves only one instance can run at a time! 🎉

## 6. Run the Full Test Suite

```bash
python tests/test_concurrent_execution.py
```

This launches 5 concurrent processes and verifies only 1 succeeds.

## Next Steps

- Explore `examples/decorator_usage.py` - Add locking with a decorator
- Explore `examples/mixin_usage.py` - Use the mixin pattern
- Read the full [README.md](README.md) for detailed documentation
- Integrate the framework into your own workflows!

## Integration Cheat Sheet

### Option 1: Context Manager (Direct)
```python
from framework import PostgresLockManager

lock_mgr = PostgresLockManager(conn_string)
with lock_mgr.acquire_workflow_lock("my_workflow") as acquired:
    if acquired:
        # Your code here
```

### Option 2: Decorator
```python
from framework import PostgresLockManager, with_workflow_lock

lock_mgr = PostgresLockManager(conn_string)

@with_workflow_lock(lock_mgr, workflow_id="my_workflow")
def my_workflow():
    # Your code here
```

### Option 3: Mixin
```python
from framework import LockableWorkflowMixin

class MyWorkflow(LockableWorkflowMixin):
    def __init__(self, lock_mgr):
        self.setup_locking(lock_mgr)
    
    def run(self):
        with self.acquire_lock():
            # Your code here
```

## Troubleshooting

### Connection Error
```
Error: could not connect to server
```

**Solution**: Make sure PostgreSQL is running and connection string is correct.

### Permission Error
```
ERROR:  permission denied
```

**Solution**: Grant privileges in PostgreSQL:
```sql
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO your_user;
```

### Lock Never Released
```
Workflow is always locked
```

**Solution**: Check for crashed processes. Locks are session-based and automatically released when connection closes. Restart PostgreSQL if needed:
```bash
# View active locks
psql -U postgres -d langgraph_db -c "SELECT * FROM pg_locks WHERE locktype='advisory';"
```

## Need Help?

- Check the [README.md](README.md) for detailed documentation
- Review examples in `examples/` directory
- Open an issue on GitHub

Happy coding! 🚀

