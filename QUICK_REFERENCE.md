# Quick Reference - Workflow Resume Features

**Version:** 0.9.0 | [Full Guide →](RESUME_GUIDE.md)

---

## 🚀 30-Second Setup

### Auto-Resume (Recommended)

```python
from framework import WorkflowAutoResume, create_lock_manager_with_retry

lock_mgr = create_lock_manager_with_retry(POSTGRES_CONN)
auto_resume = WorkflowAutoResume(
    postgres_conn=POSTGRES_CONN,
    lock_manager=lock_mgr,
    resume_function=lambda tid: my_workflow(tid, resume=True)
)
auto_resume.start()  # Done! 🎉
```

---

## 📖 Common Tasks

### Find Failed Workflows

```python
from framework import WorkflowResumeManager

resume_mgr = WorkflowResumeManager(POSTGRES_CONN, lock_mgr)
failed = resume_mgr.find_failed_workflows()

for wf in failed:
    print(f"Thread: {wf.thread_id}, Checkpoint: {wf.checkpoint_id}")
```

### Resume Single Workflow

```python
result = resume_mgr.resume_workflow(
    thread_id="workflow_123",
    resume_function=lambda tid: my_workflow(tid, resume=True)
)

if result['status'] == 'success':
    print("✅ Resumed!")
```

### Resume All Failed

```python
summary = resume_mgr.resume_all_failed(
    resume_function=lambda tid: my_workflow(tid, resume=True)
)
print(f"Resumed {summary['success']}/{summary['total']}")
```

### Check Auto-Resume Status

```python
status = auto_resume.get_status()
print(f"Running: {status['running']}")
print(f"Tracked: {status['tracked_workflows']}")
print(f"Successful: {status['statistics']['successful_resumes']}")
```

---

## ⚙️ Configuration

### Custom Auto-Resume Config

```python
from framework import AutoResumeConfig

config = AutoResumeConfig(
    check_interval=30,         # Check every 30 seconds
    max_retries=5,             # Try up to 5 times
    backoff_seconds=120,       # Start with 2-minute backoff
    cleanup_old_checkpoints=True  # Auto-cleanup
)

auto_resume = WorkflowAutoResume(..., config=config)
```

### Configuration Options

| Parameter | Default | Description |
|-----------|---------|-------------|
| `check_interval` | 60 | Seconds between checks |
| `min_age_minutes` | 5 | Min age to consider failed |
| `max_age_hours` | 24 | Max age to consider |
| `max_retries` | 3 | Max retry attempts |
| `backoff_seconds` | 60 | Base backoff time (exponential) |
| `cleanup_old_checkpoints` | False | Enable auto-cleanup |
| `cleanup_days` | 7 | Days to keep checkpoints |

---

## 🎯 Production Pattern

```python
# production_app.py
import logging
import atexit
import signal
from framework import (
    create_lock_manager_with_retry,
    WorkflowAutoResume,
    AutoResumeConfig
)

logger = logging.getLogger(__name__)

# Setup
lock_mgr = create_lock_manager_with_retry(POSTGRES_CONN, max_attempts=10)

config = AutoResumeConfig(
    check_interval=60,
    max_retries=5,
    cleanup_old_checkpoints=True,
    cleanup_days=30
)

auto_resume = WorkflowAutoResume(
    postgres_conn=POSTGRES_CONN,
    lock_manager=lock_mgr,
    resume_function=lambda tid: my_workflow(tid, resume=True),
    config=config
)

# Start
auto_resume.start()
logger.info("✅ Auto-resume enabled")

# Cleanup on shutdown
def cleanup():
    auto_resume.stop()
    lock_mgr.close()

atexit.register(cleanup)
signal.signal(signal.SIGTERM, lambda s, f: cleanup())

# Your app runs...
# Workflows automatically resume on failure! 🚀
```

---

## 🐛 Troubleshooting

### No Failed Workflows Found

```python
# Check PostgreSQL directly
import psycopg2
conn = psycopg2.connect(POSTGRES_CONN)
cursor = conn.cursor()
cursor.execute("SELECT COUNT(*) FROM checkpoints")
print(f"Total checkpoints: {cursor.fetchone()[0]}")
```

### Resume Keeps Failing

```python
# Debug single workflow
result = resume_mgr.resume_workflow(
    thread_id="problem_workflow",
    resume_function=my_resume_func
)
print(f"Status: {result['status']}")
print(f"Error: {result.get('error')}")
```

### Check If Auto-Resume Running

```python
status = auto_resume.get_status()
if not status['running']:
    auto_resume.start()  # Restart
```

---

## 📊 Monitoring

### Health Check

```python
# Flask/FastAPI endpoint
@app.get("/health")
def health():
    auto_resume_status = auto_resume.get_status()
    
    return {
        "healthy": auto_resume_status['running'],
        "tracked_workflows": auto_resume_status['tracked_workflows'],
        "successful_resumes": auto_resume_status['statistics']['successful_resumes'],
        "failed_resumes": auto_resume_status['statistics']['failed_resumes']
    }
```

### Log Monitoring

```python
# Key log messages to watch for:
# INFO: "Detected failed workflow: {thread_id}"
# INFO: "✅ Resume successful: {thread_id}"
# ERROR: "❌ Resume failed: {thread_id}"
# ERROR: "Max retries exceeded for {thread_id}"
```

---

## 🔐 Safety Guarantees

### Multi-Instance Safe

```
✅ Only ONE instance can resume a workflow at a time
✅ Advisory locks prevent concurrent attempts
✅ Works across any number of deployed instances
```

### Exponential Backoff

```
Retry 1: Wait  60s
Retry 2: Wait 120s
Retry 3: Wait 240s
Retry 4: Wait 480s
Retry 5: Give up (if max_retries=5)
```

---

## 📚 Documentation

| Document | Purpose |
|----------|---------|
| [RESUME_GUIDE.md](RESUME_GUIDE.md) | **Complete guide** (600+ lines) |
| [V0.9.0_RELEASE_NOTES.md](V0.9.0_RELEASE_NOTES.md) | Release notes |
| [examples/resume_workflow_example.py](examples/resume_workflow_example.py) | Manual resume examples |
| [examples/auto_resume_example.py](examples/auto_resume_example.py) | Auto-resume examples |

---

## ✅ Checklist

Production deployment checklist:

- [ ] Lock manager created with retry
- [ ] Resume function defined for your workflow
- [ ] Auto-resume config tuned for environment
- [ ] Auto-resume started
- [ ] Cleanup handlers registered (atexit, signals)
- [ ] Health check endpoint added
- [ ] Logging configured
- [ ] Tested with failed workflow
- [ ] Monitoring/alerting setup

---

## 🎉 Quick Tips

1. **Start with defaults** - They work well for most cases
2. **Monitor statistics** - Use `get_status()` regularly
3. **Tune for your environment** - Dev vs staging vs prod configs
4. **Enable cleanup in production** - Prevent disk space issues
5. **Test resume function** - Ensure it works before enabling auto-resume

---

## 🆘 Support

- **Full Documentation:** [RESUME_GUIDE.md](RESUME_GUIDE.md)
- **Examples:** Run `python examples/auto_resume_example.py`
- **Issues:** Check logs and error messages

---

**That's it! Your workflows are now self-healing! 🚀**

**Version:** 0.9.0 | **Status:** Production Ready ✅

