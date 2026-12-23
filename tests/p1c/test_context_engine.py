import json
import os
import subprocess
from pathlib import Path

import pytest
from cmstack.context_engine import ContextEngine


@pytest.fixture
def project(tmp_path):
    (tmp_path / "PROJECT_MAP.md").write_text(
        "# Project map\nModule ownership and routes are documented here.\n", encoding="utf-8"
    )
    (tmp_path / "cmstack.toml").write_text(
        '[application]\nfactory="app:create_app"\n', encoding="utf-8"
    )
    (tmp_path / "contracts").mkdir()
    (tmp_path / "contracts/openapi.json").write_text(
        json.dumps({"paths": {"/api/items": {"get": {"operationId": "list_items"}}}}),
        encoding="utf-8",
    )
    (tmp_path / ".cmstack").mkdir()
    (tmp_path / ".cmstack/components.json").write_text(
        '{"components":[{"id":"Button","source":"packages/cmvue/Button.vue"}]}',
        encoding="utf-8",
    )
    (tmp_path / "packages/cmstack/src/cmstack/auth").mkdir(parents=True)
    (tmp_path / "packages/cmstack/src/cmstack/auth/permissions.py").write_text(
        "def check_permission(user, permission):\n    return permission in user.permissions\n",
        encoding="utf-8",
    )
    (tmp_path / "apps/reference/web/src/pages").mkdir(parents=True)
    (tmp_path / "apps/reference/web/src/pages/Items.vue").write_text(
        "<!-- item page -->\nexport default { name: 'ItemsPage' }\n", encoding="utf-8"
    )
    (tmp_path / "apps/reference/modules").mkdir(parents=True)
    (tmp_path / "apps/reference/modules/items.json").write_text(
        '{"id":"items","permissions":{"items.read":["user"]}}', encoding="utf-8"
    )
    (tmp_path / "tests/p1c").mkdir(parents=True)
    (tmp_path / "tests/p1c/test_permissions.py").write_text(
        "def test_permission_denied():\n    assert True\n", encoding="utf-8"
    )
    (tmp_path / "packages/cmstack/package.json").write_text(
        '{"name":"cmstack","dependencies":{"fastapi":"*"}}', encoding="utf-8"
    )
    (tmp_path / ".env").write_text("API_SECRET=never index me", encoding="utf-8")
    (tmp_path / "packages/cmstack/src/cmstack/secrets.py").write_text(
        "hidden credential data", encoding="utf-8"
    )
    return tmp_path


def test_index_searches_project_map_contracts_components_and_source(project):
    engine = ContextEngine(project)
    status = engine.index()

    assert status.stale is False
    assert status.indexed_files >= 7
    assert engine.status().stale is False
    assert engine.search("list_items API", categories=["api"]).hits[0].path == (
        "contracts/openapi.json"
    )
    assert engine.search("Button component").hits[0].path == ".cmstack/components.json"
    assert engine.search("ItemsPage", categories=["pages"]).hits[0].path.endswith("Items.vue")
    assert engine.search("items.read", categories=["modules"]).hits[0].path.endswith("items.json")
    assert (
        engine.search("check_permission", categories=["permissions"])
        .hits[0]
        .path.endswith("permissions.py")
    )
    assert all("secret" not in hit.path.lower() for hit in engine.search("credential").hits)
    assert all("never index me" not in hit.excerpt for hit in engine.search("API_SECRET").hits)


def test_status_detects_added_changed_deleted_and_index_refresh(project):
    engine = ContextEngine(project)
    engine.index()
    source = project / "packages/cmstack/src/cmstack/auth/permissions.py"
    source.write_text("def check_permission(user):\n    return False\n", encoding="utf-8")
    added = project / "apps/reference/api/router.py"
    added.parent.mkdir(parents=True)
    added.write_text("def list_items():\n    pass\n", encoding="utf-8")
    (project / "tests/p1c/test_permissions.py").unlink()

    status = engine.status()

    assert status.stale is True
    assert status.changed_files == [
        "apps/reference/api/router.py",
        "packages/cmstack/src/cmstack/auth/permissions.py",
    ]
    assert status.deleted_files == ["tests/p1c/test_permissions.py"]
    refreshed = engine.index()
    assert refreshed.stale is False
    assert set(refreshed.changed_files) == set(status.changed_files)
    assert refreshed.deleted_files == status.deleted_files
    assert engine.status().stale is False


def test_search_refreshes_index_and_reports_current_state(project):
    engine = ContextEngine(project)
    engine.index()
    source = project / "packages/cmstack/src/cmstack/auth/permissions.py"
    source.write_text(
        "def check_permission(user):\n    return changed_permission\n", encoding="utf-8"
    )

    result = engine.search("changed_permission")

    assert result.stale is False
    assert engine.status().stale is False
    assert result.hits[0].path.endswith("permissions.py")


def test_search_is_bounded_deterministic_and_json_serializable(project):
    engine = ContextEngine(project, max_file_bytes=4096)
    engine.index()

    first = engine.search("permission", max_files=1, max_chars=200, excerpt_chars=40)
    second = engine.search("permission", max_files=1, max_chars=200, excerpt_chars=40)

    assert first.model_dump(mode="json") == second.model_dump(mode="json")
    assert len(first.hits) == 1
    assert len(first.hits[0].excerpt) <= 40
    assert len(first.hits[0].path) + len(first.hits[0].excerpt) <= 200
    assert isinstance(json.loads(first.model_dump_json()), dict)


def test_ignores_binary_oversize_and_generated_index_files(project):
    (project / "packages/cmstack/src/cmstack/image.bin").write_bytes(b"\xff\xfe")
    (project / "packages/cmstack/src/cmstack/large.py").write_text("x" * 5000, encoding="utf-8")
    engine = ContextEngine(project, max_file_bytes=2048)
    engine.index()

    paths = {doc.path for doc in engine._documents.values()}
    assert "packages/cmstack/src/cmstack/image.bin" not in paths
    assert "packages/cmstack/src/cmstack/large.py" not in paths
    assert ".cmstack/context-index.json" not in paths


def test_status_excludes_non_context_trees_but_keeps_project_sources(project):
    excluded_files = {
        ".tools/cache.py": "excluded_tools",
        "node_modules/pkg/index.js": "excluded_node_modules",
        ".pnpm-store/v3/index.json": "excluded_pnpm",
        ".cache/pip/wheels/cache.py": "excluded_cache",
        "reports/run.json": "excluded_reports",
        "packages/sample.egg-info/PKG-INFO": "excluded_metadata",
        "dist/cmstack.py": "excluded_dist",
        "build/cmstack.py": "excluded_build",
        "docs/p0-b-cmvue-design/proposal.md": "excluded_design",
    }
    for relative, content in excluded_files.items():
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    kept = {
        "docs/architecture.md": "kept_docs",
        "packages/cmstack/src/cmstack/runtime.py": "kept_source",
        "apps/reference/api/router.py": "kept_app",
        "examples/demo.py": "kept_example",
        "tests/p1c/test_runtime.py": "kept_test",
        "tools/check.py": "kept_tool",
    }
    for relative, content in kept.items():
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    engine = ContextEngine(project)
    all_files = [path for path in project.rglob("*") if path.is_file() and not path.is_symlink()]
    status = engine.status()
    candidates = engine._paths()
    candidate_paths = {path.relative_to(project).as_posix() for path in candidates}

    assert status.stale is True
    assert all(relative not in candidate_paths for relative in excluded_files)
    assert all(relative in candidate_paths for relative in kept)
    assert len(candidates) < len(all_files)


def test_rejects_empty_query(project):
    with pytest.raises(ValueError, match="searchable token"):
        ContextEngine(project).search("---")


def test_rejects_index_path_outside_project(project, tmp_path):
    with pytest.raises(ValueError, match="inside the project root"):
        ContextEngine(project, index_path=project.parent / "outside-index.json")


def test_skips_source_symlinks_and_redacts_high_confidence_credentials(project, tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text(
        "API_KEY='sk-12345678901234567890'\n"
        "password = 'correct-horse-battery-staple'\n"
        "Authorization: Bearer abcdefghijklmnopQRST\n"
        "DATABASE_URL=postgresql://alice:supersecret@db.example/items\n",
        encoding="utf-8",
    )
    link = project / "packages/cmstack/src/cmstack/outside.py"
    try:
        link.symlink_to(outside)
        symlink_created = True
    except (OSError, NotImplementedError):
        symlink_created = False
    regular = project / "packages/cmstack/src/cmstack/runtime_config.py"
    regular.write_text(
        "API_KEY='sk-12345678901234567890'\n"
        "password = 'correct-horse-battery-staple'\n"
        "DATABASE_URL=postgresql://alice:supersecret@db.example/items\n",
        encoding="utf-8",
    )

    engine = ContextEngine(project)
    engine.index()

    paths = {document.path for document in engine._documents.values()}
    if symlink_created:
        assert "packages/cmstack/src/cmstack/outside.py" not in paths
    indexed_text = "\n".join(document.text for document in engine._documents.values())
    assert "sk-12345678901234567890" not in indexed_text
    assert "correct-horse-battery-staple" not in indexed_text
    assert "supersecret" not in indexed_text
    assert "[REDACTED]" in indexed_text


def test_mtime_change_is_stale_even_when_content_hash_is_same(project):
    engine = ContextEngine(project)
    engine.index()
    path = project / "PROJECT_MAP.md"
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000))

    status = engine.status()

    assert status.stale is True
    assert status.changed_files == ["PROJECT_MAP.md"]


def test_scaffold_and_nested_app_sources_are_searchable(tmp_path):
    app = tmp_path / "examples/demo"
    fixtures = {
        "src/app/modules/stock/models.py": "models",
        "src/app/modules/stock/router.py": "api",
        "src/app/modules/stock/tests/test_router.py": "tests",
        "web/src/modules/stock/StockView.vue": "pages",
        "web/src/generated/schema.d.ts": "api",
        "modules/stock.json": "modules",
        "migrations/env.py": "migrations",
        "permissions/stock.json": "permissions",
        "design/baseline-tokens.json": "design",
        "sdk/src/stock.ts": "api",
        "pyproject.toml": "dependencies",
        "package.json": "dependencies",
        "pnpm-lock.yaml": "dependencies",
        "requirements-lite.lock": "dependencies",
        ".cmstack/modules.json": "modules",
        ".cmstack/schemas/ComponentRegistry.schema.json": "component",
    }
    for path in fixtures:
        (app / path).parent.mkdir(parents=True, exist_ok=True)
        (app / path).write_text("inventory_marker", encoding="utf-8")
    for root in (app, tmp_path):
        hits = ContextEngine(root).search("inventory_marker", max_files=32).hits
        assert {
            str((root / h.path).relative_to(app).as_posix()): h.category for h in hits
        } == fixtures


def test_fresh_engines_reuse_terms_and_do_not_rewrite_unchanged_cache(project, monkeypatch):
    source_reads = []
    original_open = Path.open
    cache = ContextEngine(project).index_path

    def track_open(path, mode="r", *args, **kwargs):
        if path != cache and path.is_relative_to(project) and "r" in mode:
            source_reads.append(path.relative_to(project).as_posix())
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", track_open)
    hit = ContextEngine(project).search("check_permission", max_files=1)
    assert (
        len(source_reads) == len(set(source_reads)) == ContextEngine(project).status().indexed_files
    )
    source_reads.clear()
    stamp = cache.stat().st_mtime_ns
    assert not ContextEngine(project).status().stale
    assert not ContextEngine(project).index().changed_files
    assert not ContextEngine(project).search("missing_marker").hits
    assert not source_reads
    assert ContextEngine(project).search("check_permission", max_files=1) == hit
    assert source_reads == [hit.hits[0].path]
    assert cache.stat().st_mtime_ns == stamp
    source_reads.clear()
    (project / "PROJECT_MAP.md").write_text("new_map_marker", encoding="utf-8")
    assert ContextEngine(project).status().changed_files == ["PROJECT_MAP.md"]
    assert ContextEngine(project).search("new_map_marker").hits[0].path == "PROJECT_MAP.md"
    assert source_reads == ["PROJECT_MAP.md"]


def test_prunes_local_private_and_data_directories_before_descent(project, monkeypatch):
    folders = [
        ".local",
        "unrelated",
        "apps/demo/.local",
        "src/private",
        "src/credentials",
        "src/.ssh",
        "src/data",
        "src/uploads",
        "src/backups",
        "src/production-data",
        "web/node_modules",
        "examples/demo/docs/p0-b-cmvue-design",
        ".cmstack/snapshots",
    ]
    for folder in folders:
        directory = project / folder
        directory.mkdir(parents=True)
        (directory / "record.json").write_text("private_marker", encoding="utf-8")
    original = os.scandir

    def track_scan(directory):
        assert Path(directory).relative_to(project).as_posix() not in folders
        return original(directory)

    monkeypatch.setattr(os, "scandir", track_scan)
    assert not ContextEngine(project).search("private_marker").hits


def test_credentials_are_absent_from_excerpts_and_persistent_cache(project):
    content = (
        'public_marker\n{"api_key": "first phrase, still secret", "token": "second_value"}\n'
        "CM_SERVICE_PASSWORD='third phrase with spaces'\n"
        "Authorization: Basic YWJjZGVmZ2hpamts\n"
        'api_key = """multiline_one\nmultiline_two"""\n'
        "client_secret: |\n  yaml_one\n  yaml_two\n"
        "Cookie: session=first_cookie; sid=second_cookie\n"
        "command --password 'argument value'\n"
        "https://open.feishu.cn/open-apis/bot/v2/hook/forbidden-hook-value\n"
        "postgresql://alice:hidden_value@example.org/dev\n"
        "-----BEGIN RSA PRIVATE KEY-----\nsecret_body\n-----END RSA PRIVATE KEY-----\n"
        "last_marker\n"
    )
    (project / "packages/config.py").write_text(content, encoding="utf-8")
    engine = ContextEngine(project)
    engine.index()
    cache = engine.index_path.read_text(encoding="utf-8")
    assert "public_marker" not in cache
    output = (
        ContextEngine(project).search("public_marker password='supplied value'").model_dump_json()
    )
    for value in (
        "first phrase",
        "still secret",
        "second_value",
        "third phrase",
        "with spaces",
        "YWJjZGVmZ2hpamts",
        "hidden_value",
        "secret_body",
        "supplied value",
        "multiline_two",
        "yaml_two",
        "second_cookie",
        "argument value",
        "forbidden-hook-value",
    ):
        assert value not in cache and value not in output
    assert "last_marker" in output and "[REDACTED]" in output


def test_links_and_junctions_cannot_redirect_reads_or_cache(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    outside = tmp_path / "external"
    outside.mkdir()
    (outside / "unrelated.py").write_text("outside_marker", encoding="utf-8")
    for name in ("src", ".cmstack"):
        link = workspace / name
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True)
        else:
            link.symlink_to(outside, target_is_directory=True)
        if name == "src":
            assert not ContextEngine(workspace)._paths()
        else:
            with pytest.raises(ValueError, match="inside the project root"):
                ContextEngine(workspace).index()
    assert not (outside / "context-index.json").exists()


def test_rebuilds_corrupt_cache_and_bounds_large_results(project):
    cache = ContextEngine(project).index_path
    cache.write_text('{"schema_version": 2, "files": {"../escape.py": {}}}', encoding="utf-8")
    for i in range(40):
        (project / f"packages/sample{i:02}.py").write_text("x " * 2000 + "target_marker")
    engine = ContextEngine(project)
    assert engine.status().stale
    result = engine.search("target_marker", max_files=999, max_chars=999999, excerpt_chars=99999)
    assert 0 < len(result.hits) <= 32
    assert len(result.hits) + result.omitted_hits == 40
    assert sum(len(h.path) + len(h.excerpt) for h in result.hits) <= 24000
    assert all(len(h.excerpt) <= 2400 and "target_marker" in h.excerpt for h in result.hits)
    with pytest.raises(ValueError, match="512"):
        engine.search("x" * 513)


def test_non_text_sources_do_not_make_the_refreshed_index_stale(project):
    for name, content in (("notutf.py", b"\xff\xfe"), ("nul.txt", b"nul_marker\0")):
        (project / "packages" / name).write_bytes(content)
    engine = ContextEngine(project)
    assert not engine.search("nul_marker").hits
    assert not engine.status().stale
    (project / "packages/notutf.py").write_text("text_marker", encoding="utf-8")
    assert ContextEngine(project).search("text_marker").hits[0].path == "packages/notutf.py"
