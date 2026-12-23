"""Deterministic, bounded local search over a CMStack project."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import tempfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter_ns

from pydantic import BaseModel, ConfigDict

_TOKEN = re.compile(r"[a-zA-Z_][a-zA-Z0-9_.-]+|[\u3400-\u9fff]+")
_IDENTIFIER_PART = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+")
_IDENTIFIER = re.compile(r"[A-Za-z._-]{3,96}")
_INDEX_VERSION = 3  # Identifier parts and Han bigrams change the stored term counts.
_TASK_TERMS = {
    "权限": ("permission", "permissions"),
    "校验": ("validate", "check"),
    "登录": ("login",),
    "用户": ("user", "users"),
    "任务": ("task", "tasks"),
    "租约": ("lease",),
    "重试": ("retry",),
    "恢复": ("recover", "recovery"),
    "表单": ("form",),
    "按钮": ("button",),
    "组件": ("component",),
    "发票": ("invoice", "invoices"),
    "库存": ("inventory",),
    "迁移": ("migration", "migrations"),
}
_EXTENSIONS = {
    ".md",
    ".rst",
    ".txt",
    ".py",
    ".pyi",
    ".toml",
    ".json",
    ".yaml",
    ".yml",
    ".ini",
    ".cfg",
    ".ts",
    ".tsx",
    ".js",
    ".mjs",
    ".cjs",
    ".jsx",
    ".vue",
    ".html",
    ".css",
    ".sql",
    ".sh",
    ".ps1",
    ".xml",
    ".tpl",
    ".lock",
}
_EXCLUDED_DIRS = {
    "venv",
    "node_modules",
    "pnpm-store",
    "pnpm-cache",
    "yarn-cache",
    "yarn_cache",
    "pip-cache",
    "npm-cache",
    "__pypackages__",
    "__pycache__",
    "dist",
    "build",
    "target",
    "out",
    "_build",
    "artifacts",
    "wheelhouse",
    "coverage",
    "reports",
    "test-results",
    "playwright-report",
    "vendor",
    "local",
    "data",
    "pgdata",
    "postgres-data",
    "storage",
    "uploads",
    "blobs",
    "backups",
    "backup",
    "dumps",
    "logs",
    "tmp",
}
_SECRET_NAME = re.compile(
    r"(^|[._-])(secrets?|credentials?|private|id_rsa|id_ed25519|passwords?|"
    r"token|api[_-]?keys?|prod|production|dump|backup|db|sqlite3?|pem|pfx|p12)([._-]|$)",
    re.IGNORECASE,
)
_SECRET_ASSIGNMENT = re.compile(
    # Reject impossible initials before trying every case-insensitive alternative.
    r"(?i)(?=[atpsdcw])((?:api[_-]?key|token|authorization|password|passwd|secret(?:[_-]?key)?|"
    r"private[_-]?key|database[_-]?url|connection[_-]?string|cookie|webhook[_-]?url|\bauth)"
    r"[\"']?\s*[:=]\s*)"
    r"(?:[|>][-+]?[ \t]*(?:\r?\n[ \t]+[^\r\n]*)+"
    r"|(?:\"\"\"|''')(?s:.*?)(?:\"\"\"|'''|\Z)"
    r"""|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`[^`]*`|[^\r\n,}\]]+)"""
)
_SECRET_OPTION = re.compile(
    r"(?i)(--(?:password|passwd|api-key|token|secret|access-token)\s+)"
    r"""(?:"[^"\n]*"|'[^'\n]*'|\S+)"""
)
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [^\r\n-]*PRIVATE KEY-----.*?(?:-----END [^\r\n-]*PRIVATE KEY-----|\Z)", re.S
)
_BEARER_CREDENTIAL = re.compile(r"(?i)(?=b)(\b(?:bearer|basic)\s+)[A-Za-z0-9._~+/=-]{6,}")
_JWT_CREDENTIAL = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_URI_CREDENTIAL = re.compile(r"(://)[^/\s]+(@)")
_HOOK_CREDENTIAL = re.compile(r"(?i)(/(?:bot/v2/hook|webhooks|services)/)[\w./-]{12,}")
_TOKEN_CREDENTIAL = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[\w-]{18,}|"
    r"xox[baprs]-[\w-]{10,}|AKIA[A-Z0-9]{16})\b"
)
_SOURCE_ROOTS = (
    "packages",
    "apps",
    "examples",
    "tests",
    "contracts",
    "docs",
    "tools",
    "src",
    "api",
    "web",
    "sdk",
    "permissions",
    "modules",
    "migrations",
    "design",
    ".cmstack",
)
_ANCHOR_FILES = {
    "agents.md",
    "project_map.md",
    "readme.md",
    "gemini.md",
    "cmstack.toml",
    "alembic.ini",
    "project-map.json",
}
_REGISTRIES = {"project-map.json", "modules.json", "components.json", "registry.json"}
_DEPENDENCY = re.compile(
    r"(?:pyproject\.toml|(?:package|package-lock)\.json|pnpm-(?:lock|workspace)\.yaml|"
    r"(?:yarn|poetry|uv|pdm|pipfile)\.lock|requirements(?:[._-][\w.-]+)?\.(?:txt|lock))$"
)


class ContextDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str
    sha256: str
    mtime_ns: int
    size_bytes: int
    category: str
    text: str


class ContextIndexStatus(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    indexed_files: int
    changed_files: list[str]
    deleted_files: list[str]
    stale: bool


class ContextSearchHit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str
    category: str
    score: float
    excerpt: str


class ContextSearchResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    query: str
    hits: list[ContextSearchHit]
    stale: bool
    omitted_hits: int = 0


def _parts(token: str):
    if not token.isascii():
        if len(token) > 2:
            for i in range(len(token) - 1):
                yield token[i : i + 2]
    elif _IDENTIFIER.fullmatch(token) and not (
        token.isalpha() and (token.islower() or token.isupper())
    ):
        # Avoid exploding lockfile hashes, versions and encoded binary strings.
        for part in _IDENTIFIER_PART.findall(token):
            if 1 < len(part) < len(token):
                yield part.lower()


def _counts(value: str) -> Counter[str]:
    # Split each distinct identifier once per file. Preserve exact identifiers so
    # a query for a missing symbol doesn't match every file with a shared suffix.
    terms = Counter()
    for token, n in Counter(_TOKEN.findall(value)).items():
        terms[token.lower()] += n
        for part in _parts(token):
            terms[part] += n
    return terms


def _tokens(value: str) -> list[str]:
    tokens = []
    for token in _TOKEN.findall(value):
        tokens.append(token.lower())
        if not token.isascii():
            tokens.extend(_parts(token))
    return list(dict.fromkeys(tokens))


def _redact_secrets(text: str) -> str:
    """Mask high-confidence credential values while preserving surrounding source text."""
    text = _PRIVATE_KEY.sub("[REDACTED]", text)
    text = _SECRET_ASSIGNMENT.sub(r"\1[REDACTED]", text)
    text = _SECRET_OPTION.sub(r"\1[REDACTED]", text)
    text = _BEARER_CREDENTIAL.sub(r"\1[REDACTED]", text)
    if "eyJ" in text:
        text = _JWT_CREDENTIAL.sub("[REDACTED]", text)
    text = _URI_CREDENTIAL.sub(r"\1[REDACTED]\2", text)
    text = _HOOK_CREDENTIAL.sub(r"\1[REDACTED]", text)
    if any(prefix in text for prefix in ("sk-", "gh", "github_pat_", "xox", "AKIA")):
        text = _TOKEN_CREDENTIAL.sub("[REDACTED]", text)
    return text


def _category(path: str) -> str:
    name = path.lower()
    *parts, filename = name.split("/")
    if _DEPENDENCY.fullmatch(filename):
        return "dependencies"
    if "tests" in parts or filename.startswith("test_") or ".spec." in filename:
        return "tests"
    if name.endswith((".md", ".rst")):
        return "docs"
    if "migrations" in parts:
        return "migrations"
    if "design" in parts:
        return "design"
    if (
        "pages" in parts
        or "page" in parts
        or (name.endswith(".vue") and ("/web/src/modules/" in "/" + name or filename == "page.vue"))
    ):
        return "pages"
    if "component" in name or name.endswith(".vue"):
        return "component"
    if "permission" in name:
        return "permissions"
    if filename in {"modules.json", "cmstack-module.json"} or (
        "modules" in parts and filename.endswith(".json")
    ):
        return "modules"
    if "model" in filename or "models" in parts or filename in {"schema.py", "schemas.py"}:
        return "models"
    if "rbac" in parts or "auth" in parts:
        return "permissions"
    if (
        "contracts" in parts
        or "generated" in parts
        or "sdk" in parts
        or filename in {"router.py", "openapi.json", "api.ts", "contracts.py"}
    ):
        return "api"
    if "modules" in parts:
        return "modules"
    return "source"


def _allowed_directory(name: str, parent: str) -> bool:
    if not parent and name not in _SOURCE_ROOTS:
        return False
    if parent == ".cmstack":
        return name == "schemas"
    return (
        name not in _EXCLUDED_DIRS
        and name != "p0-b-cmvue-design"
        and not name.endswith(".egg-info")
        and (not name.startswith(".") or name == ".cmstack")
        and not _SECRET_NAME.search(name)
    )


def _allowed_file(name: str, parent: str) -> bool:
    if (
        name.startswith(".")
        or _SECRET_NAME.search(name)
        or name == "context-index.json"
        or ".env." in name
        or ".local." in name
        or name in {"tokens.json", "tokens.txt"}
        and parent != "design"
    ):
        return False
    if not parent:
        return name in _ANCHOR_FILES or bool(_DEPENDENCY.fullmatch(name))
    if parent == ".cmstack":
        return name in _REGISTRIES
    return os.path.splitext(name)[1] in _EXTENSIONS


def _linked(info: os.stat_result) -> bool:
    # Python 3.11 has no Path.is_junction(). NTFS junctions are reparse points.
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _term_id(term: str) -> str:
    # Persist neither source excerpts nor literal terms, even for unrecognized secrets.
    return hashlib.blake2b(term.encode(), digest_size=12).hexdigest()


class ContextEngine:
    """Build and search a small local text index without external services."""

    def __init__(
        self,
        root: str | Path = ".",
        *,
        index_path: str | Path | None = None,
        max_file_bytes: int = 262_144,
        diagnostics: bool = False,
    ):
        self.root = Path(root).resolve()
        self.index_path = (
            Path(index_path) if index_path else self.root / ".cmstack/context-index.json"
        )
        if not self.index_path.is_absolute():
            self.index_path = self.root / self.index_path
        self._check_index_path()
        self.max_file_bytes = max(1, int(max_file_bytes))
        self._documents: dict[str, ContextDocument] = {}
        self._metadata: dict[str, dict] = {}
        self.metrics: dict[str, float | int | bool] | None = {} if diagnostics else None

    @contextmanager
    def _measure(self, phase: str):
        if self.metrics is None:
            yield
            return
        if phase == "total_ms":
            self.metrics = dict.fromkeys(
                (
                    "scan_ms",
                    "read_ms",
                    "hash_ms",
                    "redact_ms",
                    "tokenize_ms",
                    "cache_read_ms",
                    "cache_write_ms",
                    "score_ms",
                    "total_ms",
                    "scanned_files",
                    "read_files",
                    "read_bytes",
                    "reused_files",
                    "tokenized_files",
                ),
                0,
            )
            self.metrics["cache_hit"] = False
        start = perf_counter_ns()
        try:
            yield
        finally:
            self.metrics[phase] += (perf_counter_ns() - start) / 1_000_000

    def _check_index_path(self) -> None:
        if (
            not self.index_path.is_relative_to(self.root)
            or self.index_path.resolve() != self.index_path
            or self.index_path == self.root
        ):
            raise ValueError("Context index path must be inside the project root without links")

    def _scan(self) -> dict[str, os.stat_result]:
        # Prune before descending. DirEntry.stat uses directory metadata on Windows.
        found = {}
        pending = [(self.root, "")]
        while pending:
            directory, prefix = pending.pop()
            parent = prefix.rsplit("/", 1)[-1].lower()
            with os.scandir(directory) as entries:
                for entry in entries:
                    name = entry.name.lower()
                    relative = f"{prefix}/{entry.name}" if prefix else entry.name
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if _allowed_directory(name, parent) and not _linked(
                                entry.stat(follow_symlinks=False)
                            ):
                                pending.append((entry.path, relative))
                        elif _allowed_file(name, parent) and Path(entry.path) != self.index_path:
                            info = entry.stat(follow_symlinks=False)
                            if (
                                stat.S_ISREG(info.st_mode)
                                and not _linked(info)
                                and info.st_size <= self.max_file_bytes
                            ):
                                found[relative] = info
                    except FileNotFoundError:
                        continue
        return found

    def _paths(self) -> list[Path]:
        return [self.root / name for name in sorted(self._scan())]

    def _read_index(self) -> dict[str, dict] | None:
        self._check_index_path()
        try:
            raw = json.loads(self.index_path.read_text(encoding="utf-8"))
            if (
                raw.get("schema_version") != _INDEX_VERSION
                or not isinstance(raw.get("files"), dict)
                or raw.keys() != {"schema_version", "files"}
            ):
                return None
            for path, record in raw["files"].items():
                *dirs, name = path.lower().split("/")
                parent = ""
                for part in dirs:
                    if not _allowed_directory(part, parent):
                        return None
                    parent = part
                if (
                    not _allowed_file(name, parent)
                    or "\\" in path
                    or ":" in path
                    or not isinstance(record, dict)
                    or record.keys() != {"sha256", "terms", "mtime_ns", "ctime_ns", "size_bytes"}
                    or any(
                        type(record[k]) is not int for k in ("mtime_ns", "ctime_ns", "size_bytes")
                    )
                    or record["size_bytes"] < 0
                    or (
                        record["sha256"] is not None
                        and not re.fullmatch(r"[0-9a-f]{64}", record["sha256"])
                    )
                    or not isinstance(record.get("terms"), dict)
                    or (record["sha256"] is None and record["terms"])
                    or not all(
                        len(key) == 24 and type(n) is int and 0 < n <= record["size_bytes"]
                        for key, n in record["terms"].items()
                    )
                ):
                    return None
            return raw["files"]
        except (OSError, TypeError, ValueError, AttributeError, RecursionError):
            return None

    def _write_index(self, records: dict[str, dict]) -> None:
        self._check_index_path()
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.index_path.parent, delete=False
        )
        temporary = Path(handle.name)
        try:
            with handle:
                handle.write(
                    json.dumps(
                        {"schema_version": _INDEX_VERSION, "files": records}, separators=(",", ":")
                    )
                )
                handle.write("\n")
            temporary.replace(self.index_path)
        finally:
            temporary.unlink(missing_ok=True)

    def _read_source(self, relative: str, info: os.stat_result) -> bytes:
        path = self.root / relative
        if path.resolve(strict=True) != path:
            raise OSError("Source path changed during scan")
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            # Windows DirEntry.stat does not populate the file ID.
            expected = info if info.st_ino else path.lstat()
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(opened, expected):
                raise OSError("Source identity changed during scan")
            data = stream.read(self.max_file_bytes + 1)
        if self.metrics is not None:
            self.metrics["read_files"] += 1
            self.metrics["read_bytes"] += len(data)
        if len(data) != info.st_size or opened.st_mtime_ns != info.st_mtime_ns:
            raise OSError("Source metadata changed during scan")
        return data

    def _read_document(self, relative: str, info: os.stat_result) -> ContextDocument | None:
        with self._measure("read_ms"):
            data = self._read_source(relative, info)
            if b"\0" in data:
                return None
            try:
                text = data.decode("utf-8")
            except UnicodeError:
                return None
        with self._measure("hash_ms"):
            digest = hashlib.sha256(data).hexdigest()
        with self._measure("redact_ms"):
            text = _redact_secrets(text)
        return ContextDocument(
            path=relative,
            sha256=digest,
            mtime_ns=info.st_mtime_ns,
            size_bytes=len(data),
            category=_category(relative),
            text=text,
        )

    def _refresh(self, *, write: bool) -> ContextIndexStatus:
        with self._measure("cache_read_ms"):
            saved = self._read_index()
        previous = saved or {}
        records = {}
        changed = []
        documents = {}
        failed = False
        with self._measure("scan_ms"):
            candidates = sorted(self._scan().items())
        if self.metrics is not None:
            self.metrics["scanned_files"] = len(candidates)
            self.metrics["cache_hit"] = saved is not None
        for name, info in candidates:
            old = previous.get(name)
            stamp = {
                "mtime_ns": info.st_mtime_ns,
                "ctime_ns": info.st_ctime_ns,
                "size_bytes": info.st_size,
            }
            if old is not None and all(old.get(k) == v for k, v in stamp.items()):
                records[name] = old
                if self.metrics is not None:
                    self.metrics["reused_files"] += 1
                continue
            if not write:
                changed.append(name)
                continue
            try:
                document = self._read_document(name, info)
            except OSError:
                # A transient read failure must not mark a text file as binary forever.
                changed.append(name)
                failed = True
                continue
            if document is None:
                # Remember binary/non-UTF-8 files so they don't make every status stale.
                records[name] = {**stamp, "sha256": None, "terms": {}}
                continue
            changed.append(name)
            documents[name] = document
            with self._measure("tokenize_ms"):
                counts = _counts(document.text)
            if self.metrics is not None:
                self.metrics["tokenized_files"] += 1
            with self._measure("hash_ms"):
                terms = {_term_id(term): n for term, n in counts.items()}
            records[name] = {
                **stamp,
                "sha256": document.sha256,
                "terms": terms,
            }
        before = {name for name, entry in previous.items() if entry.get("sha256")}
        current = {name for name, entry in records.items() if entry.get("sha256")}
        deleted = sorted(before - current - set(changed))
        if write:
            if saved is None or changed or deleted or records != previous:
                with self._measure("cache_write_ms"):
                    self._write_index(records)
            self._metadata = records
            self._documents = documents
        return ContextIndexStatus(
            indexed_files=len(current if write else before),
            changed_files=changed,
            deleted_files=deleted,
            stale=failed or (not write and (saved is None or bool(changed or deleted))),
        )

    def status(self) -> ContextIndexStatus:
        """Compare file metadata only. No source reads or writes."""
        with self._measure("total_ms"):
            return self._refresh(write=False)

    def index(self) -> ContextIndexStatus:
        """Rebuild only changed term counts, reusing previous CLI runs."""
        with self._measure("total_ms"):
            return self._refresh(write=True)

    def search(
        self,
        query: str,
        *,
        categories: list[str] | None = None,
        max_files: int = 8,
        max_chars: int = 12_000,
        excerpt_chars: int = 900,
    ) -> ContextSearchResult:
        """Return deterministic relevance-ranked excerpts within strict output bounds."""
        with self._measure("total_ms"):
            if len(query) > 512:
                raise ValueError("Search query must be at most 512 characters")
            with self._measure("redact_ms"):
                query = _redact_secrets(query)
            with self._measure("tokenize_ms"):
                query_terms = _tokens(query)
                aliases = dict.fromkeys(
                    t for word in query_terms for t in _TASK_TERMS.get(word, ())
                )
                query_terms.extend(t for t in aliases if t not in query_terms)
            if not query_terms:
                raise ValueError("Search query must contain at least one searchable token")
            limit = min(32, max(0, int(max_files)))
            budget = min(24_000, max(0, int(max_chars)))
            excerpt_limit = min(2400, max(1, int(excerpt_chars)))
            if categories is not None:
                categories = ["component" if c == "components" else c for c in categories]
            stale = self._refresh(write=True).stale
            with self._measure("hash_ms"):
                terms = [_term_id(term) for term in query_terms]
            with self._measure("score_ms"):
                scored = self._rank(terms, categories)
            return self._results(query, query_terms, scored, limit, budget, excerpt_limit, stale)

    def _rank(self, terms: list[str], categories: list[str] | None) -> list[tuple[float, str]]:
        docs = {
            name: entry["terms"]
            for name, entry in self._metadata.items()
            if entry.get("sha256") and (categories is None or _category(name) in categories)
        }
        doc_freq = {term: sum(term in counts for counts in docs.values()) for term in terms}
        scored = []
        for name, counts in docs.items():
            score = 0.0
            for term in terms:
                frequency = counts.get(term, 0)
                if frequency:
                    idf = math.log(1 + (len(docs) - doc_freq[term] + 0.5) / (doc_freq[term] + 0.5))
                    score += idf * frequency / (frequency + 1.2)
            if score:
                scored.append((score, name))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return scored

    def _results(
        self,
        query: str,
        query_terms: list[str],
        scored: list[tuple[float, str]],
        limit: int,
        budget: int,
        excerpt_limit: int,
        stale: bool,
    ) -> ContextSearchResult:
        hits: list[ContextSearchHit] = []
        invalid = []
        for score, name in scored:
            if len(hits) >= limit or budget <= 0:
                break
            available = min(excerpt_limit, budget - len(name))
            if available <= 0:
                continue
            document = self._documents.get(name)
            if document is None:
                try:
                    document = self._read_document(name, (self.root / name).lstat())
                except OSError:
                    document = None
                if document is None or document.sha256 != self._metadata[name]["sha256"]:
                    stale = True
                    invalid.append(name)
                    continue
            excerpt = self._excerpt(document.text, query_terms, available)
            hits.append(
                ContextSearchHit(
                    path=name, category=document.category, score=round(score, 6), excerpt=excerpt
                )
            )
            budget -= len(name) + len(excerpt)
        if invalid:
            # A same-size edit with a restored timestamp can evade the metadata
            # scan. Drop mismatched hashes so the next request reindexes them.
            for name in invalid:
                del self._metadata[name]
            with self._measure("cache_write_ms"):
                self._write_index(self._metadata)
        return ContextSearchResult(
            query=query,
            hits=hits,
            stale=stale,
            omitted_hits=len(scored) - len(hits),
        )

    @staticmethod
    def _excerpt(text: str, terms: list[str], limit: int) -> str:
        # Center even a single-line JSON contract on the match.
        wanted = set(terms)
        position = 0
        for match in _TOKEN.finditer(text):
            token = match[0]
            if token.lower() in wanted:
                position = match.start()
                break
            part = next((p for p in _parts(token) if p in wanted), None)
            if part is not None:
                position = match.start() + token.lower().index(part)
                break
        start = max(0, position - limit // 3)
        return text[start : start + limit].strip()
