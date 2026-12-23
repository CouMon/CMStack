from pathlib import Path

import pytest

from tools.p3a_release_hygiene import audit


def _write(root: Path, relative: str, content: bytes | str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode())


def test_clean_release_tree_passes(tmp_path: Path) -> None:
    _write(tmp_path, "src/cmstack/__init__.py", "__version__ = '0.2.3'\n")
    _write(tmp_path, "README.md", "Install from the release archive.\n")
    result = audit(tmp_path)
    assert result.status == "PASS"
    assert result.findings == ()
    assert result.file_count == 2


@pytest.mark.parametrize(
    ("relative", "content", "code"),
    [
        ("runtime/app.sqlite", b"SQLite format 3", "DENIED_RUNTIME_ARTIFACT"),
        ("runtime/.env", "PASSWORD=super-secret-value", "DENIED_CREDENTIAL_FILE"),
        (".venv/bin/python", b"binary", "DENIED_DIRECTORY"),
        ("config/settings.json", '{"path": "C:\\\\Users\\\\release-user\\\\project"}', "ABSOLUTE_PATH"),
        ("config/settings.json", '{"token": "a-real-token-value"}', "INLINE_SECRET"),
        ("keys/server.pem", "-----BEGIN PRIVATE KEY-----\nabc\n", "DENIED_CREDENTIAL_FILE"),
        (
            "design/proposals/styles/studio.css",
            "/* internal prototype */\n",
            "DENIED_INTERNAL_MATERIAL",
        ),
    ],
)
def test_release_tree_fails_on_sensitive_content(
    tmp_path: Path, relative: str, content: bytes | str, code: str
) -> None:
    _write(tmp_path, relative, content)
    result = audit(tmp_path)
    assert result.status == "FAIL"
    assert any(item.code == code for item in result.findings)


def test_placeholder_secret_and_env_reference_are_allowed(tmp_path: Path) -> None:
    _write(tmp_path, "config/example.toml", 'token = "${CMSTACK_TOKEN}"\npassword = "<set-at-runtime>"\n')
    result = audit(tmp_path)
    assert result.status == "PASS"
