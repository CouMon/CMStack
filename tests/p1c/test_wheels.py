import zipfile

import pytest

from tools.p1c_wheels import VENDOR, build, verified_files


@pytest.mark.parametrize("fault", ["content", "size", "missing", "duplicate", "self_hash"])
def test_invalid_wheel_record_is_rejected(tmp_path, fault):
    source = VENDOR / "cmstack_module_tasks-0.1.0-py3-none-any.whl"
    files = verified_files(source)
    record = next(n for n in files if n.endswith(".dist-info/RECORD"))
    rows = files[record].decode().splitlines()
    name, digest, _ = rows[0].split(",")
    if fault == "content":
        files[name] += b"x"
        rows[0] = f"{name},{digest},{len(files[name])}"
    elif fault == "size":
        rows[0] = f"{name},{digest},{len(files[name]) + 1}"
    elif fault == "missing":
        rows.pop(0)
    elif fault == "duplicate":
        rows.append(rows[0])
    else:
        rows[rows.index(f"{record},,")] = f"{record},{digest},0"
    files[record] = "\n".join(rows).encode()
    wheel = tmp_path / source.name
    with zipfile.ZipFile(wheel, "w") as archive:
        for path, data in files.items():
            archive.writestr(path, data)
    with pytest.raises(ValueError, match="RECORD"):
        verified_files(wheel)


def test_historical_cache_in_template_is_rejected():
    with pytest.raises(ValueError, match="bytecode"):
        verified_files(VENDOR / "cmstack-0.2.2-py3-none-any.whl")


def test_nonempty_delivery_is_preserved(tmp_path):
    existing = tmp_path / "LICENSE"
    existing.write_bytes(b"previous")
    with pytest.raises(ValueError, match="empty output"):
        build(tmp_path)
    assert existing.read_bytes() == b"previous"
