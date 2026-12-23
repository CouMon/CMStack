"""Explicit, recorded runtime settings for a matched allocator experiment."""

from pathlib import Path

VARIANTS = {
    "baseline": {},
    "mmap128k": {"MALLOC_MMAP_THRESHOLD_": "131072"},
}


def api_environment(variant):
    if variant not in VARIANTS:
        raise ValueError("Unknown runtime variant; expected baseline or mmap128k")
    return dict(VARIANTS[variant])


def environment_lines(variant):
    return "".join(f"{key}={value}\n" for key, value in api_environment(variant).items())


def observed_allocator_environment(pid):
    # Read only allocator controls into evidence; never disclose application secrets.
    found = {}
    for field in (Path("/proc") / str(pid) / "environ").read_bytes().split(b"\0"):
        key, separator, value = field.partition(b"=")
        if separator and (key.startswith(b"MALLOC_") or key == b"GLIBC_TUNABLES"):
            found[key.decode("ascii")] = value.decode("ascii")
    return found
