import hashlib
import json
import shutil
import uuid
from contextlib import closing, contextmanager
from io import BytesIO
from pathlib import Path

import pytest
from alembic import command
from cmstack.auth.models import User
from cmstack.auth.router import hasher
from cmstack.config import Settings
from cmstack.database import make_engine, session_factory
from cmstack.errors import reject
from cmstack.project import assemble_project, migration_config
from cmstack_official.files.recovery import backup, reconcile, restore
from cmstack_official.files.storage import LocalStorage
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def file_app(tmp_path, monkeypatch):
    appdir = tmp_path / "app"
    shutil.copytree(ROOT / "examples/automation-studio/migrations", appdir / "migrations")
    shutil.copyfile(ROOT / "examples/automation-studio/alembic.ini", appdir / "alembic.ini")
    (appdir / "modules").mkdir()
    shutil.copyfile(ROOT / "examples/automation-studio/modules/auth.json", appdir / "modules/auth.json")
    package = ROOT / "packages/modules/files/src/cmstack_official/files"
    bundle = json.loads((package / "cmstack-module.json").read_text())
    (appdir / "modules/files.json").write_text(json.dumps(bundle["manifest"]))
    for target, source in bundle["files"].items():
        dest = appdir / target
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(package / source, dest)
    (appdir / "cmstack.toml").write_text(
        '[modules]\nenabled=["auth","files"]\nmanifests=["modules/auth.json","modules/files.json"]\n'
    )
    monkeypatch.chdir(appdir)
    monkeypatch.setenv("CM_ENV", "test")
    monkeypatch.setenv("CM_SQLITE_JOURNAL", "DELETE")
    monkeypatch.setenv("CM_ORIGIN", "http://testserver")
    monkeypatch.setenv("CM_DATABASE_URL", "sqlite:///" + (tmp_path / "files.db").as_posix())
    monkeypatch.setenv("CM_FILES_ROOT", str(tmp_path / "storage"))
    monkeypatch.delenv("CM_MODULES", raising=False)
    command.upgrade(migration_config(), "heads")
    engine = make_engine(Settings.from_env())
    with session_factory(engine)() as db:
        for name in ["alice", "bob"]:
            db.add(User(id=name, username=name, role="admin", password_hash=hasher.hash("test-pass-42!")))
        db.commit()
    with TestClient(assemble_project()) as client:
        client.headers["origin"] = "http://testserver"
        login(client, "alice")
        yield client, engine, LocalStorage(tmp_path / "storage")
    engine.dispose()


def login(client, username):
    r = client.post("/api/v1/auth/login", json={"username": username, "password": "test-pass-42!"})
    assert r.status_code == 200, r.text
    client.headers["x-csrf-token"] = r.json()["csrf_token"]


def upload(client, data, name="sample.txt", kind="text/plain"):
    return client.post("/api/v1/automation/files/upload", content=data,
                       headers={"x-filename": name, "content-type": kind})


def test_stream_upload_dedupe_ownership_and_delete(file_app):
    client, _, storage = file_app
    content = b"large streaming content\n" * 10000
    first = upload(client, content)
    assert first.status_code == 201, first.text
    a = first.json()
    assert a["size"] == len(content) and a["sha256"] == hashlib.sha256(content).hexdigest()
    second = upload(client, content).json()
    assert a["id"] != second["id"] and len(list(storage.blobs.iterdir())) == 1
    download = client.get(f'/api/v1/automation/files/{a["id"]}/download')
    assert download.status_code == 200 and download.content == content
    assert download.headers["content-disposition"].startswith("attachment;")
    login(client, "bob")
    assert client.get(f'/api/v1/automation/files/{a["id"]}').status_code == 404
    assert client.get(f'/api/v1/automation/files/{a["id"]}/download').status_code == 404
    assert client.delete(f'/api/v1/automation/files/{a["id"]}').status_code == 404
    login(client, "alice")
    assert client.delete(f'/api/v1/automation/files/{a["id"]}').status_code == 204
    assert storage.path(a["sha256"]).exists()
    assert client.delete(f'/api/v1/automation/files/{second["id"]}').status_code == 204
    assert not storage.path(a["sha256"]).exists()


class MemoryUpload:
    def __init__(self, store):
        self.store = store
        self.buffer = BytesIO()
        self.finished = False

    def write(self, chunk):
        assert not self.store.locked and not self.finished
        self.buffer.write(chunk)

    def finish(self):
        assert not self.store.locked
        self.finished = True

    def publish(self, digest):
        assert self.store.locked and self.finished
        data = self.buffer.getvalue()
        assert hashlib.sha256(data).hexdigest() == digest
        created = digest not in self.store.objects
        self.store.objects.setdefault(digest, data)
        return created

    def close(self):
        self.buffer.close()


class MemoryStorage:
    def __init__(self):
        self.objects = {}
        self.locked = False
        self.uploads = []
        self.readers = []

    @contextmanager
    def lock(self):
        assert not self.locked
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    def stage(self):
        staged = MemoryUpload(self)
        self.uploads.append(staged)
        return staged

    def open(self, digest):
        if digest not in self.objects:
            raise FileNotFoundError(digest)
        reader = BytesIO(self.objects[digest])
        self.readers.append(reader)
        return reader

    def delete(self, digest):
        assert self.locked
        self.objects.pop(digest, None)


def test_injected_storage_streams_and_cleans_up_on_failure(file_app, monkeypatch):
    client, _, local = file_app
    store = MemoryStorage()
    client.app.state.files_storage = store
    data = b"streamed content\n" * 10000
    row = upload(client, data).json()
    url = f'/api/v1/automation/files/{row["id"]}'
    assert client.get(url + "/download").content == data
    assert store.readers[-1].closed
    assert upload(client, b"invalid", kind="image/png").status_code == 415

    def reject_audit(*args):
        reject(503, "audit_failed", "Simulated metadata transaction failure")

    with monkeypatch.context() as patch:
        patch.setattr("cmstack_official.files.router.emit", reject_audit)
        assert upload(client, b"new blob").status_code == 503
        assert upload(client, data).status_code == 503
    assert store.objects == {row["sha256"]: data}
    assert len(store.uploads) == 4 and all(item.buffer.closed for item in store.uploads)
    missing = store.objects.pop(row["sha256"])
    response = client.get(url + "/download")
    assert response.status_code == 503 and response.json()["code"] == "blob_missing"
    store.objects[row["sha256"]] = missing
    assert client.delete(url).status_code == 204
    assert not store.objects and not store.locked
    assert not list(local.blobs.iterdir()) and not list(local.temporary.iterdir())


def test_size_type_traversal_and_auth_checks(file_app, monkeypatch):
    client, _, storage = file_app
    monkeypatch.setenv("CM_FILES_MAX_BYTES", "100000")
    assert upload(client, b"x" * 100001).status_code == 413
    assert upload(client, b"x", name="../escape.txt").status_code == 422
    assert upload(client, b"x", kind="text/html").status_code == 415
    assert upload(client, b"not png", kind="image/png").status_code == 415
    assert upload(client, b"\xff", kind="text/plain").status_code == 415
    assert not list(storage.temporary.iterdir()) and not list(storage.blobs.iterdir())
    client.headers["x-csrf-token"] = "wrong"
    assert upload(client, b"x").status_code == 403
    client.headers["origin"] = "https://untrusted.example"
    assert upload(client, b"x").status_code == 403


def test_paired_backup_restore_and_orphan_reconciliation(file_app, tmp_path):
    client, engine, storage = file_app
    row = upload(client, b"recover me").json()
    destination = tmp_path / "paired-backup"
    manifest = backup(engine, storage, destination)
    assert manifest["metadata_count"] == 1
    receipt = restore(engine.url.render_as_string(hide_password=False), destination,
                      str(tmp_path / "recovered.db"), tmp_path / "recovered-files")
    assert receipt == {"restore_verified": True, "files_verified": 1}
    assert (tmp_path / "recovered-files/blobs" / row["sha256"]).read_bytes() == b"recover me"
    orphan = hashlib.sha256(b"orphan").hexdigest()
    with closing(storage.stage()) as staged:
        staged.write(b"orphan")
        staged.finish()
        with storage.lock():
            staged.publish(orphan)
    assert reconcile(engine, storage)["orphans"] == [orphan]
    assert reconcile(engine, storage, True)["removed"] == 1
    (destination / "blobs" / row["sha256"]).write_bytes(b"corrupted")
    with pytest.raises(ValueError):
        restore(engine.url.render_as_string(hide_password=False), destination,
                str(tmp_path / "invalid.db"), tmp_path / "invalid-files")
    assert not (tmp_path / "invalid.db").exists()


def test_storage_rejects_digest_paths(tmp_path):
    storage = LocalStorage(tmp_path / "files")
    with pytest.raises(ValueError):
        storage.open("../secrets")


def test_storage_rejects_symlinks(tmp_path):
    storage = LocalStorage(tmp_path / "files")
    digest = "a" * 64
    target = tmp_path / "private.txt"
    target.write_text("private")
    try:
        storage.path(digest).symlink_to(target)
    except OSError:
        pytest.skip("Symlink privilege unavailable; requires Linux verification")
    with pytest.raises(ValueError):
        storage.open(digest)


def test_paired_restore_on_both_databases(automation, tmp_path, monkeypatch):
    client, engine, _ = automation
    storage = LocalStorage(__import__("os").environ["CM_FILES_ROOT"])
    response = upload(client, b"durable paired file")
    assert response.status_code == 201, response.text
    row = response.json()
    archive = tmp_path / "backup"
    assert backup(engine, storage, archive)["metadata_count"] == 1
    destination = (str(tmp_path / "restored.db") if engine.dialect.name == "sqlite"
                   else "cmstack_p1b_restore_" + uuid.uuid4().hex[:12])
    restored_files = tmp_path / "restored-files"
    receipt = restore(engine.url.render_as_string(hide_password=False), archive,
                      destination, restored_files)
    assert receipt == {"restore_verified": True, "files_verified": 1}
    assert (restored_files / "blobs" / row["sha256"]).read_bytes() == b"durable paired file"
