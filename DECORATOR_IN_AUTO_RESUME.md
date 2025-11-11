# Where the Decorator is Used in Auto-Resume

**Question:** Why doesn't the auto-resume example show the `@with_workflow_lock` decorator?

**Answer:** Because the decorator is used **AUTOMATICALLY** by the framework! You don't need to add it yourself.

---

## 🎯 The Design Pattern

### **Separation of Concerns**

The framework follows a **"batteries included"** design where:
- **Users** write simple resume functions
- **Framework** adds lock protection automatically

This provides:
- ✅ **Simple API** - Just pass a function
- ✅ **Safe by default** - Lock protection guaranteed
- ✅ **Flexible** - Can use decorator explicitly if needed

---

## 📍 Where the Decorator is Actually Used

### **Location 1: WorkflowResumeManager** (`framework/workflow_resume.py`)

**Line:** ~274

```python
class WorkflowResumeManager:
    def resume_workflow(
        self,
        thread_id: str,
        resume_function: Callable[[str], Any],
        blocking: bool = False,
        timeout_seconds: Optional[int] = None
    ) -> Dict[str, Any]:
        lock_id = f"resume_{thread_id}"
        
        @with_workflow_lock(
            self.lock_manager,
            workflow_id=lock_id,
            blocking=blocking,
            timeout_seconds=timeout_seconds,
            on_locked="raise"
        )
        def _do_resume():
            logger.info(f"Resuming workflow: {thread_id}")
            
            # Get current status before resume
            before = self.get_checkpoint_status(thread_id)
            if before:
                logger.info(f"Current checkpoint: {before.checkpoint_id}")
            
            # Call user-provided resume function
            result = resume_function(thread_id)  # <-- YOUR FUNCTION CALLED HERE
            
            # Verify completion
            after = self.get_checkpoint_status(thread_id)
            
            return {
                "result": result,
                "before_checkpoint": before.checkpoint_id if before else None,
                "after_checkpoint": after.checkpoint_id if after else None,
                "completed": after.is_complete if after else False
            }
        
        try:
            resume_data = _do_resume()  # <-- Decorator ensures lock protection
            
            logger.info(f"✅ Resume successful for {thread_id}")
            
            return {
                "status": "success",
                "thread_id": thread_id,
                **resume_data
            }
            
        except WorkflowAlreadyRunningError:
            logger.warning(f"⚠️ Workflow {thread_id} already being resumed")
            return {
                "status": "already_running",
                "thread_id": thread_id,
                "message": "Another process is already resuming this workflow"
            }
```

---

## 🔄 Call Flow

### **What Happens When Auto-Resume Runs**

```
1. WorkflowAutoResume detects failed workflow
   └─ thread_id = "workflow_abc123"

2. WorkflowAutoResume calls resume_manager.resume_workflow()
   └─ resume_manager.resume_workflow(
        thread_id="workflow_abc123",
        resume_function=user_provided_function
      )

3. WorkflowResumeManager applies @with_workflow_lock decorator
   └─ Acquires PostgreSQL advisory lock for "resume_workflow_abc123"

4. Lock acquired successfully (or raises WorkflowAlreadyRunningError)
   └─ Calls user_provided_function("workflow_abc123")

5. User's function executes (resumes workflow)
   └─ Workflow resumes from checkpoint

6. Lock automatically released
   └─ Another instance can now resume if needed
```

---

## 💡 Why This Design?

### **Comparison of Approaches**

#### **❌ Without Framework (Manual)**

```python
# User has to remember to add decorator everywhere
@with_workflow_lock(lock_mgr, workflow_id=f"resume_{tid}")
def my_resume_func(thread_id):
    return execute_workflow(thread_id=thread_id, resume=True)

auto_resume = WorkflowAutoResume(
    resume_function=my_resume_func
)
```

**Problems:**
- ❌ Easy to forget decorator
- ❌ Verbose
- ❌ Duplicated code
- ❌ Error-prone

#### **✅ With Framework (Automatic)**

```python
# User writes simple function, framework adds protection
def my_resume_func(thread_id):
    return execute_workflow(thread_id=thread_id, resume=True)

auto_resume = WorkflowAutoResume(
    resume_function=my_resume_func
)
```

**Benefits:**
- ✅ Simple and clean
- ✅ Safe by default
- ✅ Less boilerplate
- ✅ Can't forget protection

---

## 🧪 How to Verify Decorator is Working

### **Test 1: Multiple Instances**

```python
# Run this on TWO different machines/processes simultaneously

from framework import WorkflowAutoResume, create_lock_manager_with_retry

lock_mgr = create_lock_manager_with_retry(POSTGRES_CONN)

def my_resume(tid):
    print(f"Instance {os.getpid()} resuming {tid}")
    time.sleep(5)  # Simulate work
    return "done"

auto_resume = WorkflowAutoResume(
    postgres_conn=POSTGRES_CONN,
    lock_manager=lock_mgr,
    resume_function=my_resume
)

auto_resume.start()
time.sleep(120)  # Let both instances run

# Expected: Only ONE instance prints "resuming" for each workflow
# The other gets "already_running" status
```

### **Test 2: Check Locks in PostgreSQL**

```sql
-- While auto-resume is running, query active locks
SELECT 
    locktype,
    objid,
    mode,
    granted,
    pid,
    backend_start
FROM pg_locks
WHERE locktype = 'advisory'
ORDER BY backend_start DESC;

-- You'll see advisory locks for resume operations
-- Format: hash of "resume_{thread_id}"
```

### **Test 3: Check Statistics**

```python
# Check auto-resume statistics
status = auto_resume.get_status()

print(f"Successful resumes: {status['statistics']['successful_resumes']}")
print(f"Already running: {status['statistics']['already_running']}")

# "already_running" > 0 means decorator prevented concurrent resumes!
```

---

## 📚 Documentation References

| Document | Section |
|----------|---------|
| **RESUME_GUIDE.md** | "Lock Protection: How It Works" |
| **examples/auto_resume_example.py** | Example 2: "Understanding Lock Protection" |
| **DECORATOR_GUIDE.md** | Complete decorator documentation |
| **framework/workflow_resume.py** | Line 274: Implementation |

---

## ❓ FAQ

### Q: Can I use the decorator explicitly in my resume function?

**A:** Yes! But it's not necessary. The framework already applies it.

```python
# This works, but is redundant
@with_workflow_lock(lock_mgr, workflow_id="my_custom_lock")
def my_resume(tid):
    return execute_workflow(tid, resume=True)
```

The framework will add ANOTHER lock layer (lock-in-lock), which is safe but unnecessary.

### Q: What if I want different lock behavior?

**A:** Pass parameters to `resume_workflow()`:

```python
resume_mgr.resume_workflow(
    thread_id=tid,
    resume_function=my_func,
    blocking=True,        # Wait for lock instead of failing
    timeout_seconds=30    # Wait up to 30 seconds
)
```

### Q: Can I bypass the lock protection?

**A:** Not recommended, but technically yes - call your workflow directly:

```python
# ⚠️ NOT SAFE - No lock protection!
execute_workflow(thread_id=tid, resume=True)
```

**Always use the framework's resume methods for production!**

---

## ✅ Summary

**The Decorator IS Used** - Just automatically by the framework!

- **Location:** `framework/workflow_resume.py:274`
- **Applied to:** Every resume operation
- **Visible to users:** No (handled internally)
- **Benefit:** Safe by default, simple API

**Your code:**
```python
def resume(tid): return execute_workflow(tid, resume=True)
auto_resume = WorkflowAutoResume(resume_function=resume)
```

**Framework's code:**
```python
@with_workflow_lock(...)  # <-- Added automatically!
def _do_resume():
    return resume(tid)
```

**Result:** 🔐 Lock-protected, multi-instance safe, automatic!

---

**Version:** 0.9.0  
**Status:** ✅ Lock protection guaranteed  
**Developer Experience:** ✅ Simple and safe
