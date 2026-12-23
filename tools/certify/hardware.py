"""Physical allocation evidence for repeated fresh-boot measurements."""

import hashlib
import os
import re
import subprocess
from pathlib import Path


def memory_devices(text):
    sizes = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("Size:"):
            continue
        value = line.removeprefix("Size:").strip()
        if value == "No Module Installed":
            continue
        match = re.fullmatch(r"([1-9][0-9]*) (kB|MB|GB|TB)", value)
        if not match:
            raise ValueError("SMBIOS memory capacity is unavailable or ambiguous")
        sizes.append(int(match[1]) * 1024 ** {"kB": 1, "MB": 2, "GB": 3, "TB": 4}[match[2]])
    if not sizes:
        raise ValueError("No populated SMBIOS memory devices")
    return sizes


def inventory():
    # Transient system tool only; no application runtime/library is imported here.
    sizes = memory_devices(subprocess.check_output(["dmidecode", "--type", "17"], text=True))
    cpu = {}
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        key, _, value = line.partition(":")
        if key.strip() in {"vendor_id", "cpu family", "model", "model name", "stepping"}:
            cpu.setdefault(key.strip(), set()).add(value.strip())
    if not cpu:
        raise ValueError("CPU identity unavailable")
    return {
        "installed_memory_bytes": sum(sizes),
        "populated_memory_device_bytes": sorted(sizes),
        "memory_source": "SMBIOS type 17 via dmidecode; units are binary multiples",
        "cpu_identity": {key: sorted(values) for key, values in sorted(cpu.items())},
        "kernel_command_line_sha256": hashlib.sha256(
            Path("/proc/cmdline").read_bytes()
        ).hexdigest(),
        "libc": os.confstr("CS_GNU_LIBC_VERSION"),
    }


def comparison_environment(environment):
    """Compare actual hardware; MemTotal is retained as an observation, not an ID."""
    hardware = environment.get("hardware")
    if not isinstance(hardware, dict):
        return None
    installed = hardware.get("installed_memory_bytes")
    observed = environment.get("memory_total_bytes")
    if (
        type(installed) is not int
        or type(observed) is not int
        or installed <= 0
        or not 0.8 * installed <= observed <= installed
        or not hardware.get("cpu_identity")
        or not hardware.get("kernel_command_line_sha256")
        or not hardware.get("libc")
    ):
        return None
    # No raw metric is changed. Kernel-reserved pages can vary after a new boot;
    # CPU, installed RAM, boot parameters, runtime and all other fields must match.
    return {key: value for key, value in environment.items() if key != "memory_total_bytes"}
