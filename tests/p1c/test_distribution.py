import base64
import csv
import hashlib
import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

from cmstack.build import _add_third_party_notices, _is_runtime_file
from cmstack.scaffold import _repack_wheel_without_bytecode, create_project


def _wheel(path):
    files = {
        "cmstack/__init__.py": b"__version__ = '0.2.2'\n",
        "cmstack/__pycache__/cached.cpython-311.pyc": b"cache",
        "cmstack/cached.pyc": b"cache",
        "cmstack-0.2.2.dist-info/METADATA": b"Metadata-Version: 2.1\nName: cmstack\n",
    }
    record = "cmstack-0.2.2.dist-info/RECORD"
    rows = []
    for name, data in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
        rows.append([name, f"sha256={digest}", len(data)])
    output = io.StringIO(newline="")
    csv.writer(output, lineterminator="\n").writerows([*rows, [record, "", ""]])
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        archive.writestr(record, output.getvalue())
    return path


def _create(root, license=None):
    return create_project(
        SimpleNamespace(
            directory=root,
            name="distribution-test",
            license=license,
            framework_wheel=None,
            cmvue_package=None,
            sdk_package=None,
        )
    )


def test_carried_core_wheel_excludes_bytecode_and_has_valid_record(tmp_path):
    source = _wheel(tmp_path / "source.whl")
    target = tmp_path / "carried.whl"

    _repack_wheel_without_bytecode(source, target)

    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
        assert not any(Path(name).suffix in {".pyc", ".pyo"} for name in names)
        assert not any("__pycache__" in Path(name).parts for name in names)
        rows = list(csv.reader(io.StringIO(archive.read("cmstack-0.2.2.dist-info/RECORD").decode())))
        assert {row[0] for row in rows} == set(names)
        for name, digest, size in rows:
            if name.endswith(".dist-info/RECORD"):
                assert digest == size == ""
                continue
            data = archive.read(name)
            expected = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
            assert digest == f"sha256={expected}"
            assert int(size) == len(data)


def test_create_project_repacks_explicit_framework_and_copies_frontend_archives(tmp_path):
    framework = _wheel(tmp_path / "explicit-framework.whl")
    cmvue = tmp_path / "cmvue-ui-explicit.tgz"
    sdk = tmp_path / "cmstack-sdk-explicit.tgz"
    cmvue.write_bytes(b"cmvue archive")
    sdk.write_bytes(b"sdk archive")
    root = tmp_path / "explicit-app"

    create_project(
        SimpleNamespace(
            directory=root,
            name="explicit-app",
            license=None,
            framework_wheel=framework,
            cmvue_package=cmvue,
            sdk_package=sdk,
        )
    )

    with zipfile.ZipFile(root / "vendor" / framework.name) as archive:
        assert not any(Path(name).suffix in {".pyc", ".pyo"} for name in archive.namelist())
        assert not any("__pycache__" in Path(name).parts for name in archive.namelist())
    assert (root / "vendor" / cmvue.name).read_bytes() == cmvue.read_bytes()
    assert (root / "vendor" / sdk.name).read_bytes() == sdk.read_bytes()


def test_create_project_selects_latest_cmvue_semver_and_respects_explicit_package(
    tmp_path, monkeypatch
):
    import cmstack.scaffold as scaffold

    monkeypatch.setattr(scaffold, "installed_framework_wheel", lambda target: _wheel(target))
    default_root = tmp_path / "latest-cmvue"
    _create(default_root)
    assert (default_root / "vendor" / "cmvue-ui-0.2.0.tgz").is_file()
    assert not (default_root / "vendor" / "cmvue-ui-0.1.0.tgz").exists()

    explicit = tmp_path / "cmvue-ui-0.1.0.tgz"
    explicit.write_bytes(b"explicit CMVue archive")
    explicit_root = tmp_path / "explicit-cmvue"
    create_project(
        SimpleNamespace(
            directory=explicit_root,
            name="explicit-cmvue",
            license=None,
            framework_wheel=None,
            cmvue_package=explicit,
            sdk_package=None,
        )
    )
    assert (explicit_root / "vendor" / explicit.name).read_bytes() == explicit.read_bytes()
    assert not (explicit_root / "vendor" / "cmvue-ui-0.2.0.tgz").exists()


def test_generated_application_license_is_optional_and_user_selected(tmp_path, monkeypatch):
    import cmstack.scaffold as scaffold

    monkeypatch.setattr(scaffold, "installed_framework_wheel", lambda target: _wheel(target))
    no_license = tmp_path / "no-license"
    _create(no_license)
    assert "npm reka-ui" in (no_license / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")
    assert "license =" not in (no_license / "pyproject.toml").read_text()
    assert "No license is assigned to this application by default." in (
        no_license / "README.md"
    ).read_text()

    selected = tmp_path / "selected-license"
    create_project(
        SimpleNamespace(
            directory=selected,
            name="distribution-test",
            license="Apache-2.0",
            framework_wheel=None,
            cmvue_package=None,
            sdk_package=None,
        )
    )
    assert 'license = { text = "Apache-2.0" }' in (selected / "pyproject.toml").read_text()


def test_runtime_bundle_filters_python_cache_files():
    assert not _is_runtime_file(Path("src/pkg/__pycache__/mod.py"))
    assert not _is_runtime_file(Path("src/pkg/mod.pyc"))
    assert not _is_runtime_file(Path("src/pkg/mod.pyo"))
    assert _is_runtime_file(Path("src/pkg/mod.py"))


def test_runtime_notice_is_included_when_available_and_absence_is_reportable(tmp_path):
    entries = {}
    assert not _add_third_party_notices(entries, tmp_path)
    assert entries == {}

    notice = tmp_path / "THIRD_PARTY_NOTICES.txt"
    notice.write_text("Component notices\n", encoding="utf-8")
    assert _add_third_party_notices(entries, tmp_path)
    assert entries == {"THIRD_PARTY_NOTICES.txt": notice}

