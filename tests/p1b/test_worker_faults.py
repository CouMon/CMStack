import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from cmstack_official.tasks.models import Job, Worker
from cmstack_official.tasks.queue import transaction
from cmstack_official.tasks.worker import request_stop
from sqlalchemy import select


@pytest.mark.parametrize("lease_seconds", [5, 3600])
def test_idle_worker_heartbeats_and_honors_stop_between_polls(automation, monkeypatch, lease_seconds):
    from cmstack_official.tasks import worker

    _, engine, _ = automation
    active = worker.TaskWorker(engine, worker_id="idle", poll_seconds=60, lease_seconds=lease_seconds)
    elapsed = 0
    polls = []

    def sleep(seconds):
        nonlocal elapsed
        elapsed += seconds
        assert elapsed < 10, "Worker did not observe the stop request while idle"
        if elapsed >= 6:
            request_stop(engine, active.id)
            with pytest.raises(ValueError, match="already active"):
                worker.TaskWorker(engine, worker_id=active.id, lease_seconds=5).run(once=True)

    monkeypatch.setattr(worker, "time", SimpleNamespace(monotonic=lambda: elapsed, sleep=sleep))
    monkeypatch.setattr(worker, "timestamp", lambda: int(elapsed * 1000))
    monkeypatch.setattr(worker, "dispatch_schedules", lambda engine: polls.append(elapsed))
    active.run()
    assert polls == [0]
    with transaction(engine) as db:
        row = db.get(Worker, active.id)
        assert row.status == "stopped" and row.stop_requested and row.heartbeat_at >= 6000


def test_duplicate_active_worker_start_preserves_stop_request(automation):
    from cmstack_official.tasks.worker import TaskWorker

    _, engine, _ = automation
    worker = TaskWorker(engine, worker_id="active-worker")
    assert worker.heartbeat()
    request_stop(engine, worker.id)
    with pytest.raises(ValueError, match="already active"):
        TaskWorker(engine, worker_id=worker.id).run(once=True)
    with transaction(engine) as db:
        assert db.get(Worker, worker.id).stop_requested


def test_child_exit_after_poll_keeps_committed_result(automation, monkeypatch):
    from cmstack_official.tasks import worker
    from cmstack_official.tasks.queue import claim

    client, engine, _ = automation
    response = client.post("/api/v1/automation/tasks/jobs", json={"handler": "tasks.echo"})
    assert response.status_code == 201
    job = claim(engine, "exit-race")
    reads = []

    def receive():
        reads.append(True)
        return ({"completed": True}, None, False)

    receiver = SimpleNamespace(poll=lambda timeout: False, recv=receive, close=lambda: None)
    sender = SimpleNamespace(close=lambda: None)
    child = SimpleNamespace(start=lambda: None, is_alive=lambda: False,
                            join=lambda timeout: None)
    context = SimpleNamespace(Pipe=lambda duplex: (receiver, sender),
                              Process=lambda **kwargs: child)
    monkeypatch.setattr(worker.multiprocessing, "get_context", lambda method: context)
    worker.TaskWorker(engine).execute(job)
    result = client.get("/api/v1/automation/tasks/jobs/" + job.id).json()
    assert reads == [True]
    assert result["status"] == "succeeded"
    with transaction(engine) as db:
        assert db.get(Job, job.id).result == {"completed": True}


def prepare(root, monkeypatch):
    with (root / "cmstack.toml").open("a") as config:
        config.write('\n[tasks.handlers."test.fault"]\nmodule="tasks"\n'
                     'entry="fault_handlers:run"\npermission="tasks.write"\n')
    (root / "fault_handlers.py").write_text('''
import os
import time
from pathlib import Path
def run(payload, context):
    Path(payload["marker"]).write_text(str(os.getpid()))
    if payload.get("always_wait") or context["attempt"] == 1:
        time.sleep(120)
    path = Path(payload["effect"])
    try:
        with path.open("x") as f:
            f.write(context["job_id"])
    except FileExistsError:
        pass
    return {"effect": "created_once"}
''')
    monkeypatch.setenv("PYTHONPATH", str(root) + os.pathsep + str(Path(__file__).resolve().parents[2]))


def start(root):
    return subprocess.Popen([
        sys.executable, "-m", "cmstack_official.tasks.cli", "start", "--once",
        "--worker-id", "fault-worker", "--lease-seconds", "5", "--poll-seconds", "0.1",
    ], cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def wait_for(check, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.05)
    pytest.fail("Timed out waiting for fault test state")


def read_job(engine, identifier):
    with transaction(engine) as db:
        row = db.scalar(select(Job).where(Job.id == identifier))
        return row.status, row.attempts, row.error_code, row.lease_until


def alive(pid):
    if sys.platform == "linux":
        try:
            return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except FileNotFoundError:
            return False
    import psutil

    return psutil.pid_exists(pid)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux SIGKILL and parent-death verification")
def test_worker_sigkill_kills_child_and_recovers_lease(automation, monkeypatch, tmp_path):
    client, engine, root = automation
    prepare(root, monkeypatch)
    marker, effect = tmp_path / "child.pid", tmp_path / "effect"
    response = client.post("/api/v1/automation/tasks/jobs", json={
        "handler": "test.fault", "payload": {"marker": str(marker), "effect": str(effect)},
        "timeout_seconds": 30, "max_attempts": 2,
    })
    assert response.status_code == 201, response.text
    job_id = response.json()["id"]
    process = start(root)
    try:
        wait_for(lambda: marker.exists() and marker.read_text())
        child_id = int(marker.read_text())
        process.kill()
        process.wait(timeout=10)
        wait_for(lambda: not alive(child_id))
        assert not effect.exists()
        wait_for(lambda: int(time.time() * 1000) > read_job(engine, job_id)[3], seconds=8)
        recovered = start(root)
        try:
            _, error = recovered.communicate(timeout=15)
            assert recovered.returncode == 0, error.decode()
        finally:
            if recovered.poll() is None:
                recovered.kill()
                recovered.wait()
        assert read_job(engine, job_id)[:2] == ("succeeded", 2)
        assert effect.read_text() == job_id
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()


@pytest.mark.parametrize("action", ["timeout", "cancel", "stop"])
def test_worker_timeout_cancel_and_explicit_stop(automation, monkeypatch, tmp_path, action):
    client, engine, root = automation
    prepare(root, monkeypatch)
    marker, effect = tmp_path / "child.pid", tmp_path / "effect"
    response = client.post("/api/v1/automation/tasks/jobs", json={
        "handler": "test.fault", "payload": {"marker": str(marker), "effect": str(effect), "always_wait": True},
        "timeout_seconds": 2 if action == "timeout" else 30, "max_attempts": 1,
    })
    assert response.status_code == 201, response.text
    job_id = response.json()["id"]
    process = start(root)
    try:
        wait_for(lambda: marker.exists() and marker.read_text())
        child_id = int(marker.read_text())
        if action == "cancel":
            assert client.post(f"/api/v1/automation/tasks/jobs/{job_id}/cancel").status_code == 200
        elif action == "stop":
            request_stop(engine, "fault-worker")
        _, error = process.communicate(timeout=12)
        assert process.returncode == 0, error.decode()
        assert not alive(child_id)
        assert not effect.exists()
        status, attempts, error_code, _ = read_job(engine, job_id)
        assert attempts == 1
        assert status == ("cancelled" if action == "cancel" else "failed")
        if action == "timeout":
            assert error_code == "task_timeout"
        if action == "stop":
            queued = client.post("/api/v1/automation/tasks/jobs", json={"handler": "tasks.echo"})
            assert queued.status_code == 201
            restarted = start(root)
            try:
                _, error = restarted.communicate(timeout=12)
                assert restarted.returncode == 0, error.decode()
                assert read_job(engine, queued.json()["id"])[0] == "succeeded"
            finally:
                if restarted.poll() is None:
                    restarted.kill()
                    restarted.wait()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
