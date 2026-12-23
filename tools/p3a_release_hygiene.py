"""Audit a staged CMStack release tree for developer-only and secret-bearing files.

The scanner is intentionally scoped to a release staging directory. It does not walk
reports/p2c-cmstudio or remove any existing developer evidence. A release builder can
run it before creating a source archive or installer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

DENIED_DIRECTORY_NAMES = {
    ".git",
    ".local",
    ".tools",
    ".venv",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    "node_modules",
    "playwright-report",
    "test-results",
}
DENIED_FILE_NAMES = {
    ".env",
    ".env.local",
    ".env.development",
    ".env.production",
    "credentials.json",
    "secrets.json",
    "id_rsa",
    "id_ed25519",
}
DENIED_SUFFIXES = {
    ".db",
    ".db-shm",
    ".db-wal",
    ".sqlite",
    ".sqlite3",
    ".log",
    ".pyc",
    ".pyo",
}
DENIED_PATH_PREFIXES = (
    "design/proposals/styles/",
)
TEXT_SUFFIXES = {
    ".cfg",
    ".conf",
    ".ini",
    ".json",
    ".js",
    ".mjs",
    ".ts",
    ".tsx",
    ".vue",
    ".py",
    ".md",
    ".toml",
    ".yaml",
    ".yml",
    ".txt",
    ".lock",
}
# Keep the release scan strict for paths that identify a developer machine. Generic
# drive-path snippets also occur in tests and regular-expression source code, so
# those are checked only in structured configuration files where they can become
# runtime configuration.
PRIVATE_PATH_PATTERNS = (
    re.compile(r"(?i)(?<![A-Za-z0-9_])[A-Z]:[\\/]Users[\\/][^\r\n\"']+"),
    re.compile(r"(?i)(?<![A-Za-z0-9_])E:[\\/]本地项目[\\/]CMStack(?:[\\/][^\r\n\"']*)?"),
    re.compile(r"(?<![A-Za-z0-9_])/(?:home|Users)/[A-Za-z0-9_.-]+(?:/[^\r\n\"']*)?"),
)
CONFIG_PATH_PATTERNS = (
    re.compile(r"(?i)(?<![A-Za-z0-9_])(?:[A-Z]:[\\/])[^\r\n\"']+"),
    re.compile(r"(?<![A-Za-z0-9_])\\\\[^\r\n\"']+"),
)
CONFIG_SUFFIXES = {".cfg", ".conf", ".ini", ".json", ".toml", ".yaml", ".yml"}
PRIVATE_KEY_PATTERN = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
SECRET_ASSIGNMENT_PATTERN = re.compile(
    r"(?ix)(?:"
    r"(?<![A-Za-z0-9_])(?:password|passwd|secret|token|api[_-]?key)\s*=\s*['\"]([^'\"]{6,})['\"]"
    r"|['\"](?:password|passwd|secret|token|api[_-]?key)['\"]\s*:\s*['\"]([^'\"]{6,})['\"]"
    r")"
)
SYNTHETIC_FIXTURE_PREFIXES = (
    "tests/",
    "examples/warehouse/tests/",
    "tools/p2b_r1_system_test.py",
    "tools/p3a_acceptance.py",
)
SAFE_SECRET_VALUES = {
    "changeme",
    "change-me",
    "example",
    "placeholder",
    "replace-me",
    "test",
    "testing",
    "dummy",
    "none",
    "null",
    "undefined",
}


@dataclass(frozen=True)
class Finding:
    code: str
    path: str
    detail: str
    severity: str = "error"


@dataclass(frozen=True)
class AuditResult:
    root: str
    status: str
    file_count: int
    total_bytes: int
    sha256: str
    findings: tuple[Finding, ...]

    def as_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["findings"] = [asdict(item) for item in self.findings]
        return payload


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _is_placeholder(value: str) -> bool:
    normalized = value.strip().lower()
    return (
        normalized in SAFE_SECRET_VALUES
        or normalized.startswith("${")
        or normalized.startswith("<")
        or normalized.endswith("_here")
        or "os.getenv" in normalized
    )


def _iter_files(root: Path) -> Iterable[Path]:
    for path in sorted(root.rglob("*")):
        if path.is_file() or path.is_symlink():
            yield path


def audit(root: Path) -> AuditResult:
    root = root.resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"release staging directory does not exist: {root}")

    findings: list[Finding] = []
    file_count = 0
    total_bytes = 0
    digest = hashlib.sha256()
    for path in _iter_files(root):
        relative = _relative(path, root)
        parts = set(path.relative_to(root).parts)
        lowered_name = path.name.lower()
        synthetic_fixture = relative.startswith(SYNTHETIC_FIXTURE_PREFIXES)
        if relative.startswith(DENIED_PATH_PREFIXES):
            findings.append(
                Finding(
                    "DENIED_INTERNAL_MATERIAL",
                    relative,
                    "internal design-proposal material is not releasable",
                )
            )
        if path.is_symlink():
            findings.append(
                Finding("SYMLINK", relative, "release staging must contain materialized files only")
            )
            continue
        if parts & DENIED_DIRECTORY_NAMES:
            findings.append(
                Finding("DENIED_DIRECTORY", relative, "developer-only directory is not releasable")
            )
        if lowered_name in DENIED_FILE_NAMES or lowered_name.endswith(('.pem', '.key')):
            findings.append(Finding("DENIED_CREDENTIAL_FILE", relative, "credential or private-key file"))
        if any(lowered_name.endswith(suffix) for suffix in DENIED_SUFFIXES):
            findings.append(Finding("DENIED_RUNTIME_ARTIFACT", relative, "database, log, or bytecode artifact"))

        try:
            data = path.read_bytes()
        except OSError as exc:
            findings.append(Finding("UNREADABLE_FILE", relative, str(exc)))
            continue
        file_count += 1
        total_bytes += len(data)
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(data)
        if path.suffix.lower() not in TEXT_SUFFIXES and b"\0" in data[:4096]:
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        path_patterns = PRIVATE_PATH_PATTERNS
        if path.suffix.lower() in CONFIG_SUFFIXES:
            path_patterns = (*path_patterns, *CONFIG_PATH_PATTERNS)
        for pattern in path_patterns:
            match = pattern.search(text)
            if match:
                findings.append(
                    Finding("ABSOLUTE_PATH", relative, "release text contains an absolute local path")
                )
                break
        if PRIVATE_KEY_PATTERN.search(text) and not synthetic_fixture:
            findings.append(Finding("PRIVATE_KEY_CONTENT", relative, "private key material detected"))
        for match in SECRET_ASSIGNMENT_PATTERN.finditer(text):
            if synthetic_fixture:
                continue
            value = next(group for group in match.groups() if group is not None)
            if not _is_placeholder(value):
                findings.append(
                    Finding("INLINE_SECRET", relative, "credential-like assignment contains a literal value")
                )
                break

    status = "PASS" if not findings else "FAIL"
    return AuditResult(
        root=str(root),
        status=status,
        file_count=file_count,
        total_bytes=total_bytes,
        sha256=digest.hexdigest(),
        findings=tuple(findings),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="release staging directory to audit")
    parser.add_argument("--json", dest="json_path", type=Path, help="write audit JSON to this path")
    args = parser.parse_args(argv)
    try:
        result = audit(args.root)
    except ValueError as exc:
        parser.error(str(exc))
    payload = json.dumps(result.as_dict(), indent=2, ensure_ascii=False) + "\n"
    if args.json_path:
        args.json_path.parent.mkdir(parents=True, exist_ok=True)
        args.json_path.write_text(payload, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(payload)
    return 0 if result.status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

