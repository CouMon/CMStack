"""Keep the original baseline immutable while recording an evidenced runtime fix."""

import hashlib
import json
from pathlib import Path


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_source_review(root, baseline_path, review_path=None):
    root = Path(root).resolve()
    baseline_path = Path(baseline_path)
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    originals = {item["path"]: item["sha256"] for item in baseline["files"]}
    if len(originals) != len(baseline["files"]):
        raise ValueError("Duplicate original baseline path")

    def local_path(name):
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("Missing or unsafe review path: " + name)
        return path

    changed = {
        name: {"before_sha256": expected, "after_sha256": sha256(local_path(name))}
        for name, expected in originals.items()
        if sha256(local_path(name)) != expected
    }
    review = None
    if review_path is not None:
        review_path = Path(review_path).resolve()
        if not review_path.is_relative_to(root):
            raise ValueError("Review must be stored in this workspace")
        review = json.loads(review_path.read_text(encoding="utf-8"))
        if review.get("format") != 1 or review.get("original_baseline_sha256") != sha256(baseline_path):
            raise ValueError("Review does not match the retained original baseline")
        entries = review.get("changes", [])
        reviewed = {item["path"]: item for item in entries}
        if len(entries) != len(reviewed) or set(changed) != set(reviewed):
            raise ValueError("Every actual source change needs exactly one review entry")
        if not changed:
            raise ValueError("A source-change review must describe an actual change")
        for name, hashes in changed.items():
            entry = reviewed[name]
            if name.startswith("docs/p0-b-cmvue-design/"):
                raise ValueError("Antigravity design files are outside this task")
            if any(entry.get(key) != value for key, value in hashes.items()) or not entry.get("reason"):
                raise ValueError("Stale or unexplained source review: " + name)
        evidence = review.get("evidence", [])
        if not evidence:
            raise ValueError("Runtime fixes need retained regression evidence")
        for item in evidence:
            if sha256(local_path(item["path"])) != item["sha256"]:
                raise ValueError("Regression evidence hash changed: " + item["path"])
    elif changed:
        raise ValueError("Accepted baseline changed without an explicit review: " + ", ".join(changed))
    return {
        "status": "ORIGINAL_BASELINE_PLUS_REVIEWED_FIX" if changed else "UNCHANGED_BASELINE",
        "original_baseline_sha256": sha256(baseline_path),
        "original_files": len(originals),
        "unchanged_files": len(originals) - len(changed),
        "reviewed_changes": changed,
        "review_path": review_path.relative_to(root).as_posix() if review is not None else None,
        "review_sha256": sha256(review_path) if review is not None else None,
    }
