import json
from pathlib import Path

import pytest
from cmstack.context_engine import ContextEngine, _redact_secrets


@pytest.fixture
def project(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "logic.py").write_text("def renew_lease_seconds(): pass\n", encoding="utf8")
    (src / "form.ts").write_text("const InvoiceForm = '修改发票税率';", encoding="utf8")
    (src / "notes.md").write_text("发票导出历史", encoding="utf8")
    return tmp_path


@pytest.mark.parametrize(
    ("query", "wanted"),
    [
        ("如何修改发票税率", "src/form.ts"),
        ("renew lease", "src/logic.py"),
        ("调整租约", "src/logic.py"),
        ("invoice 表单", "src/form.ts"),
        ("税率 InvoiceForm", "src/form.ts"),
        ("导出历史", "src/notes.md"),
    ],
)
def test_task_terms_are_deterministic_across_languages(project, query, wanted):
    plain = ContextEngine(project)
    first = plain.search(query)
    assert first.hits[0].path == wanted
    assert plain.metrics is None
    assert "metrics" not in first.model_dump()
    measured = ContextEngine(project, diagnostics=True)
    assert first.model_dump_json() == measured.search(query).model_dump_json()
    assert measured.metrics["cache_hit"]
    assert measured.metrics["tokenized_files"] == 0


def test_stable_ties_exact_symbols_and_centered_excerpts(project):
    for name in ("zeta.py", "alpha.py"):
        (project / "src" / name).write_text("prefix " * 150 + "rebuildSearchIndex", encoding="utf8")
    engine = ContextEngine(project)
    hits = engine.search("search", excerpt_chars=45).hits
    assert [hit.path for hit in hits] == ["src/alpha.py", "src/zeta.py"]
    assert all("rebuildSearchIndex" in hit.excerpt for hit in hits)
    assert not engine.search("other_lease_seconds").hits


def test_diagnostics_split_source_cache_and_scoring_and_reset_on_each_call(project):
    engine = ContextEngine(project, diagnostics=True)
    result = engine.search("lease")
    cold = engine.metrics
    assert not cold["cache_hit"]
    assert cold["scanned_files"] == cold["read_files"] == cold["tokenized_files"] == 3
    assert cold["read_bytes"] == sum(path.stat().st_size for path in (project / "src").iterdir())
    phases = ["scan", "read", "hash", "redact", "tokenize", "cache_read", "cache_write", "score"]
    assert all(cold[f"{phase}_ms"] >= 0 for phase in phases)
    assert sum(cold[f"{phase}_ms"] for phase in phases) <= cold["total_ms"]
    assert engine.search("lease") == result
    warm = engine.metrics
    assert warm["reused_files"] == 3 and warm["read_files"] == 1
    assert warm["cache_write_ms"] == warm["tokenized_files"] == 0
    assert not engine.status().stale
    assert engine.metrics["read_files"] == engine.metrics["score_ms"] == 0
    assert cold["read_files"] == 3


def test_incremental_changes_schema_and_corrupt_cache_rebuild(project):
    engine = ContextEngine(project, diagnostics=True)
    engine.index()
    (project / "src/form.ts").unlink()
    (project / "src/logic.py").write_text("new_marker", encoding="utf8")
    (project / "src/added.py").write_text("added_marker", encoding="utf8")
    assert engine.status().stale and not engine.metrics["read_files"]
    status = engine.index()
    assert status.changed_files == ["src/added.py", "src/logic.py"]
    assert status.deleted_files == ["src/form.ts"]
    assert engine.metrics["tokenized_files"] == 2 and engine.metrics["reused_files"] == 1
    assert not engine.search("renew_lease_seconds").hits
    assert engine.search("new_marker").hits[0].path == "src/logic.py"
    cache = json.loads(engine.index_path.read_bytes())
    for invalid in ({**cache, "schema_version": 2}, {**cache, "files": {"src/logic.py": {}}}):
        engine.index_path.write_text(json.dumps(invalid), encoding="utf8")
        assert engine.status().stale
        assert engine.search("added_marker").hits[0].path == "src/added.py"
        assert not engine.metrics["cache_hit"] and engine.metrics["tokenized_files"] == 3


def test_transient_source_error_and_hash_mismatch_are_retried(project, monkeypatch):
    original = Path.open

    def unavailable(path, *args, **kwargs):
        if path.name == "logic.py":
            raise PermissionError
        return original(path, *args, **kwargs)

    engine = ContextEngine(project)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", unavailable)
        assert engine.index().stale
    assert engine.index().changed_files == ["src/logic.py"]
    cache = json.loads(engine.index_path.read_bytes())
    cache["files"]["src/logic.py"]["sha256"] = "0" * 64
    engine.index_path.write_text(json.dumps(cache), encoding="utf8")
    result = engine.search("lease")
    assert result.stale and not result.hits
    assert ContextEngine(project).search("lease").hits[0].path == "src/logic.py"


def test_redaction_fast_paths_preserve_all_assignment_initials():
    for label in (
        "API_KEY",
        "token",
        "Password",
        "secret",
        "DATABASE_URL",
        "cookie",
        "webhook_url",
    ):
        assert _redact_secrets(f"{label}=synthetic") == f"{label}=[REDACTED]"
    assert _redact_secrets("bAsIc syntheticvalue") == "bAsIc [REDACTED]"
    assert _redact_secrets("eyJ12345678.12345678.12345678") == "[REDACTED]"
    assert _redact_secrets("github_pat_" + "a" * 20) == "[REDACTED]"
