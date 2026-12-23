"""Local, application-owned design inputs and source-derived Vue component metadata."""

from __future__ import annotations

import json
import os
import re
import tarfile
import tempfile
import tomllib
from pathlib import Path, PurePosixPath
from typing import Any

_COMPONENT_ATTRIBUTE = re.compile(r"data-cm-component\s*=\s*[\"']([^\"']+)[\"']")
_PROP_DECLARATION = re.compile(
    r"defineProps\s*<\s*\{(.*?)\}\s*>|defineProps\s*\(\s*\{(.*?)\}\s*\)", re.S
)
_PROP_NAME = re.compile(r"(?:^|[;\n,])\s*([A-Za-z_$][\w$]*)\s*\??\s*:")
_SLOT = re.compile(r"<slot\b([^>]*)>", re.S)
_SLOT_NAME = re.compile(r"\bname\s*=\s*[\"']([^\"']+)[\"']")
_DYNAMIC_SLOT_NAME = re.compile(
    r":name\s*=\s*[\"']([^\"']+)[\"']|\bv-bind:name\s*=\s*[\"']([^\"']+)[\"']"
)
_DEFINE_MODEL = re.compile(
    r"\bdefineModel(?:\s*<[^>]*>)?\s*(?:\(\s*[\"']([^\"']+)[\"'])?"
)
_MODEL_VALUE_PROP = re.compile(r"\bmodelValue\s*\??\s*:")
_MODEL_VALUE_EVENT = re.compile(r"[\"']update:modelValue[\"']")
_CLASS_ATTRIBUTE = re.compile(r"\bclass\s*=\s*[\"']([^\"']+)[\"']")
_CSS_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}", re.S)
_CSS_VARIABLE = re.compile(r"var\(\s*(--cm-[\w-]+)")
_DECLARED_STATE = re.compile(r"\bdata-cm-state\s*=\s*[\"']([^\"']+)[\"']")
_INTERNAL_DESCRIPTIONS_TOKEN = re.compile(r"^--cm-descriptions-", re.I)
_PRIVATE = re.compile(
    r"(^|[._-])(env|secrets?|credentials?|private|id_rsa|id_ed25519)([._-]|$)", re.I
)
_MAX_BYTES = 1_048_576

# Behavioural notes for CMVue's public exports. Props and slots come from the shipped source.
# Public states whose visible branches use internal refs without root data-cm-state markers.
_PUBLIC_STATES = {
    "@cmvue/ui/data-table": ("empty",),
    "@cmvue/ui/file-upload": ("dragActive", "validationError"),
}
_CM_VUE = {
    "@cmvue/ui/button": (
        "Trigger an action or submit a form. Loading disables the button and sets aria-busy.",
        ["default", "disabled", "loading"],
        '<CmButton type="submit" :loading="busy">Save</CmButton>',
    ),
    "@cmvue/ui/field": (
        "Associate a label with a slotted control by id and announce a validation error.",
        ["default", "error"],
        '<CmField id="name" label="Name" :error="error"><input id="name" /></CmField>',
    ),
}


def _safe_repo_path(root: Path, path: Path) -> Path | None:
    """Reject escapes, links (including Windows junctions) and protected input trees."""
    if not path.is_relative_to(root):
        return None
    relative = path.relative_to(root)
    if relative.as_posix().casefold().split("/")[:2] == ["docs", "p0-b-cmvue-design"]:
        return None
    current = root
    for part in relative.parts:
        if part.casefold() in {"..", ".git"} or ":" in part or _PRIVATE.search(part):
            return None
        current /= part
        if current.is_symlink() or current.resolve(strict=False) != current:
            return None
    return path


def _local(root: Path, path: str | Path) -> Path:
    if not isinstance(path, (str, Path)) or not str(path).strip():
        raise ValueError("A workspace path is required")
    target = _safe_repo_path(root, root / path)
    if target is None or target == root:
        raise ValueError("Expected a contained, unlinked workspace path")
    return target


def _config(root: Path) -> dict:
    path = _local(root, "cmstack.toml")
    return tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def design_directory(root: str | Path = ".") -> Path:
    """Use the declared design boundary or the independent application's design folder."""
    repo = Path(root).resolve()
    boundaries = _config(repo).get("boundaries", {})
    configured = boundaries.get("design")
    if configured is not None and (not isinstance(configured, list) or not configured):
        raise ValueError("boundaries.design must contain a directory")
    fallback = "apps/reference/design" if (repo / "apps/reference/design").is_dir() else "design"
    directory = _local(repo, configured[0] if configured else fallback)
    for group in ("framework", "generated", "external_design_read_only"):
        for blocked in boundaries.get(group, []):
            if directory.is_relative_to(repo / blocked):
                raise ValueError("Design directory conflicts with a protected boundary")
    return directory


def _read_text(path: Path) -> str:
    if not path.is_file() or path.stat().st_size > _MAX_BYTES:
        raise ValueError("Expected a regular design input no larger than 1 MiB")
    return path.read_text(encoding="utf-8-sig")


def _read_json(root: Path, path: str | Path) -> tuple[Any, str | None]:
    target = _local(root, path)
    if target.suffix.lower() != ".json":
        raise ValueError("Design inputs must be JSON files")
    if not target.exists():
        return None, None
    return json.loads(_read_text(target)), target.relative_to(root).as_posix()


def _accepted_regions(value: Any) -> list[dict]:
    records = value.get("regions", value.get("records")) if isinstance(value, dict) else value
    if not isinstance(records, list) or not all(isinstance(item, dict) for item in records):
        raise ValueError("Expected a list of design regions")
    accepted = [
        item
        for item in records
        if str(item.get("status", item.get("state", ""))).casefold() == "accepted"
    ]
    return sorted(accepted, key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False))


def _save(root: Path, target: Path, data: Any, previous: str | None) -> dict:
    content = design_bridge_json(data)
    if len(content.encode("utf-8")) > _MAX_BYTES:
        raise ValueError("Design file exceeds 1 MiB")
    result = {"path": target.relative_to(root).as_posix(), "changed": False}
    if previous is not None and design_bridge_json(json.loads(previous)) == content:
        return result
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        temp.write_text(content, encoding="utf-8", newline="")
        if previous is None:
            # Exclusive publication prevents an independently created file being overwritten.
            try:
                os.link(temp, target)
            except FileExistsError as exc:
                raise ValueError("Design file changed during update") from exc
        else:
            if _read_text(_local(root, target)) != previous:
                raise ValueError("Design file changed during update")
            temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    result["changed"] = True
    return result


def _validate_approved_spec(data: Any) -> None:
    if not isinstance(data, dict) or data.get("status") != "approved":
        raise ValueError("Design specification requires status 'approved'")
    if not any(data.get(key) for key in ("tokens", "layout", "pages")):
        raise ValueError("Design specification requires tokens, layout or pages")
    for key, kind in (("tokens", dict), ("layout", dict), ("pages", (dict, list))):
        if key in data and not isinstance(data[key], kind):
            raise ValueError(f"Invalid design specification field: {key}")


def import_design_spec(root: str | Path, source: str | Path, *, overwrite: bool = False) -> dict:
    """Copy explicitly approved local JSON without applying or inventing visual choices."""
    repo = Path(root).resolve()
    data, _ = _read_json(repo, source)
    _validate_approved_spec(data)
    target = _local(repo, design_directory(repo) / "design-spec.json")
    previous = _read_text(target) if target.exists() else None
    if (
        previous is not None
        and overwrite is not True
        and design_bridge_json(json.loads(previous)) != design_bridge_json(data)
    ):
        raise ValueError("Existing design specification differs. Explicit overwrite required")
    return _save(repo, target, data, previous)


def record_accepted_region(
    root: str | Path,
    path: str | Path,
    *,
    start_line: int | None = None,
    end_line: int | None = None,
    reason: str = "",
) -> dict:
    """Record a whole file or an inclusive 1-based range without altering the source."""
    repo = Path(root).resolve()
    source = _local(repo, path)
    if not source.is_file() or not isinstance(reason, str):
        raise ValueError("Expected an existing workspace file and a text reason")
    record = {"path": source.relative_to(repo).as_posix(), "status": "accepted", "reason": reason}
    if start_line is not None or end_line is not None:
        if (
            type(start_line) is not int
            or type(end_line) is not int
            or not 1 <= start_line <= end_line <= len(_read_text(source).splitlines())
        ):
            raise ValueError("Expected inclusive start_line and end_line within the file")
        record.update(start_line=start_line, end_line=end_line)
    target = _local(repo, design_directory(repo) / "accepted-regions.json")
    previous = _read_text(target) if target.exists() else None
    data = json.loads(previous) if previous is not None else {"schema_version": 1, "regions": []}
    accepted = _accepted_regions(data)
    records = data.get("regions", data.get("records")) if isinstance(data, dict) else data
    if record not in accepted:
        records.append(record)
    return {**_save(repo, target, data, previous), "region": record}


def _component_metadata(
    text: str,
    source: str,
    manifest: dict,
    export: str,
    styles: tuple[str, ...] = (),
) -> dict:
    name = Path(source).stem
    package = manifest["name"]
    import_path = package + export.removeprefix(".")
    props = set()
    for match in _PROP_DECLARATION.finditer(text):
        props.update(_PROP_NAME.findall(match.group(1) or match.group(2)))
    model_props = {
        match.group(1) or "modelValue"
        for match in _DEFINE_MODEL.finditer(text)
    }
    props.update(model_props)
    models = [
        {
            "name": prop,
            "prop": prop,
            "event": f"update:{prop}",
            "source": "defineModel",
        }
        for prop in sorted(model_props)
    ]
    if _MODEL_VALUE_PROP.search(text) and _MODEL_VALUE_EVENT.search(text):
        props.add("modelValue")
        if not any(model["prop"] == "modelValue" for model in models):
            models.append(
                {
                    "name": "modelValue",
                    "prop": "modelValue",
                    "event": "update:modelValue",
                    "source": "modelValue",
                }
            )
    slots = set()
    dynamic_slots = set()
    for attrs in _SLOT.findall(text):
        dynamic_match = _DYNAMIC_SLOT_NAME.search(attrs)
        if dynamic_match:
            dynamic_slots.add(next(value for value in dynamic_match.groups() if value))
        else:
            match = _SLOT_NAME.search(attrs)
            slots.add(match.group(1) if match else "default")
    component_attributes = sorted(set(_COMPONENT_ATTRIBUTE.findall(text)))
    classes = {
        class_name
        for value in _CLASS_ATTRIBUTE.findall(text)
        for class_name in value.split()
    }
    design_tokens = {
        token
        for token in _CSS_VARIABLE.findall(text)
        if not _INTERNAL_DESCRIPTIONS_TOKEN.match(token)
    }
    for stylesheet in styles:
        for selectors, declarations in _CSS_RULE.findall(stylesheet):
            if any(
                re.search(
                    rf"(?:^|[\s,>+~])\.{re.escape(class_name)}(?:$|[\s.#:[>+~])",
                    selectors,
                )
                for class_name in classes
            ):
                design_tokens.update(
                    token
                    for token in _CSS_VARIABLE.findall(declarations)
                    if not _INTERNAL_DESCRIPTIONS_TOKEN.match(token)
                )
    purpose, states, example = _CM_VUE.get(
        import_path,
        (
            f"Vue component exported as {import_path}",
            ["default"],
            f"<{name} />",
        ),
    )
    state_names = set(states)
    state_names.update(_DECLARED_STATE.findall(text))
    state_names.update(_PUBLIC_STATES.get(import_path, ()))
    state_names.update(props & {"disabled", "loading", "error", "invalid", "open"})
    if name == "CmDescriptions":
        state_names.update({"empty", "loading", "error"})
    elif name == "CmModal":
        state_names.update({"open", "closed"})
    marker = _COMPONENT_ATTRIBUTE.search(text)
    source_line = text.count("\n", 0, marker.start()) + 1 if marker else None
    return {
        "id": name,
        "export": export,
        "source": source,
        "source_location": {
            "path": source,
            "line": source_line,
            "marker": "data-cm-component" if marker else None,
        },
        "package": package,
        "package_version": manifest.get("version"),
        "import_path": import_path,
        "component_attributes": component_attributes,
        "props": sorted(props),
        "models": sorted(models, key=lambda model: (model["prop"], model["source"])),
        "slots": sorted(slots),
        "dynamic_slots": sorted(dynamic_slots),
        "purpose": purpose,
        "states": sorted(state_names),
        "design_tokens": sorted(design_tokens),
        "examples": [example],
    }


def _exports(package: dict):
    exports = package.get("exports", {})
    if isinstance(exports, dict):
        for export, target in exports.items():
            if isinstance(target, str) and target.endswith(".vue"):
                yield export, target


def _vendored_components(repo: Path, frontend: Path) -> list[dict]:
    """Inspect the archive referenced by a fresh scaffold before pnpm install, in memory."""
    manifest, _ = _read_json(repo, frontend.parent / "package.json")
    dependency = (manifest or {}).get("dependencies", {}).get("@cmvue/ui", "")
    if not isinstance(dependency, str) or not dependency.startswith("file:../vendor/"):
        return []
    archive = _local(repo, frontend.parent.parent / dependency.removeprefix("file:../"))
    if not archive.is_file() or archive.suffix != ".tgz":
        return []
    contents = {}
    with tarfile.open(archive, mode="r|gz") as bundle:
        total = 0
        for index, member in enumerate(bundle):
            total += member.size
            if index >= 512 or total > 8 * _MAX_BYTES:
                raise ValueError("CMVue archive exceeds inspection limits")
            if not member.isfile() or not member.name.endswith((".vue", ".css", "package.json")):
                continue
            if member.size > _MAX_BYTES or member.name in contents:
                raise ValueError("Invalid component archive entry")
            contents[member.name] = bundle.extractfile(member).read().decode("utf-8")
    package = json.loads(contents.get("package/package.json", "{}"))
    if package.get("name") != "@cmvue/ui":
        return []
    styles = tuple(
        value for path, value in contents.items() if path.startswith("package/src/") and path.endswith(".css")
    )
    components = []
    for export, target in _exports(package):
        member = PurePosixPath("package") / target
        if ".." not in member.parts and not member.is_absolute() and str(member) in contents:
            source = f"{archive.relative_to(repo).as_posix()}!/{member}"
            components.append(
                _component_metadata(contents[str(member)], source, package, export, styles)
            )
    return components


def _components(repo: Path, config: dict, frontend: Path) -> list[dict]:
    manifests = config.get("components", {}).get("packages")
    if manifests is None:
        packages = _safe_repo_path(repo, repo / "packages")
        manifests = list(packages.glob("*/package.json")) if packages else []
    components = []
    for manifest in manifests:
        path = _safe_repo_path(repo, repo / manifest)
        if path is None or not path.is_file():
            continue
        package = json.loads(_read_text(path))
        package.setdefault("name", path.parent.name)
        styles = tuple(
            _read_text(css)
            for css in sorted(path.parent.glob("src/*.css"))
            if css.is_file() and _safe_repo_path(repo, css) is not None
        )
        for export, target in _exports(package):
            source = _safe_repo_path(repo, path.parent / target)
            if source is None or not source.is_relative_to(path.parent) or not source.is_file():
                continue
            components.append(
                _component_metadata(
                    _read_text(source),
                    source.relative_to(repo).as_posix(),
                    package,
                    export,
                    styles,
                )
            )
    if not any(component["package"] == "@cmvue/ui" for component in components):
        components.extend(_vendored_components(repo, frontend))
    return sorted(components, key=lambda component: (component["package"], component["export"]))


def _page_layouts(pages: Any) -> list[dict]:
    """Index the original payload by JSON Pointer without copying or inventing layout data."""
    if isinstance(pages, dict):
        entries = sorted(pages.items())
    elif isinstance(pages, list):
        entries = enumerate(pages)
    else:
        return []
    result = []
    for key, page in entries:
        pointer = "/pages/" + str(key).replace("~", "~0").replace("/", "~1")
        has_layout = isinstance(page, dict) and "layout" in page
        result.append({"page": pointer, "layout": f"{pointer}/layout" if has_layout else None})
    return result


def build_design_bridge(
    root: str | Path = ".",
    *,
    tokens_path: str | Path | None = None,
    spec_path: str | Path | None = None,
    regions_path: str | Path | None = None,
) -> dict:
    """Inspect source and design inputs. Presence does not imply visual approval."""
    repo = Path(root).resolve()
    config = _config(repo)
    frontend = _local(repo, config.get("frontend", {}).get("source", "web/src"))
    directory = design_directory(repo)
    spec, spec_source = _read_json(repo, spec_path or directory / "design-spec.json")
    guard_regions = directory / "accepted-regions.json"
    regions, regions_source = _read_json(repo, regions_path or guard_regions)
    fields = spec if isinstance(spec, dict) else {}
    approved = fields.get("status") == "approved"
    if approved:
        _validate_approved_spec(fields)
    if tokens_path is None and approved and "tokens" in fields:
        tokens, tokens_source = fields["tokens"], spec_source
        origin = "approved_spec"
    else:
        tokens, tokens_source = _read_json(repo, tokens_path or directory / "baseline-tokens.json")
        origin = "explicit" if tokens_path is not None else "baseline"
        if tokens_path is None and tokens_source is None:
            css = _local(repo, frontend / "styles.css")
            if css.is_file():
                text = re.sub(r"/\*.*?\*/", "", _read_text(css), flags=re.S)
                tokens = dict(re.findall(r"--cm-([\w-]+)\s*:\s*([^;{}]+);", text)) or None
                if tokens:
                    tokens_source = css.relative_to(repo).as_posix()
                    origin = "css"
    return {
        "schema_version": 1,
        "studio": {
            "schema_version": 1,
            "tokens_origin": origin if tokens is not None else None,
            "page_layouts": _page_layouts(fields.get("pages")),
            "guard_regions_path": guard_regions.relative_to(repo).as_posix(),
            "uses_guard_regions": _local(repo, regions_path or guard_regions) == guard_regions,
        },
        "components": _components(repo, config, frontend),
        "tokens": tokens,
        "spec": spec,
        "spec_approved": approved,
        "layout": fields.get("layout"),
        "pages": fields.get("pages"),
        "accepted_regions": _accepted_regions(regions) if regions_source else [],
        "sources": {
            "tokens": tokens_source,
            "spec": spec_source,
            "accepted_regions": regions_source,
        },
        "input_status": {
            "tokens": "PASS" if tokens is not None else "UNVERIFIED",
            "spec": "PASS" if spec is not None else "UNVERIFIED",
            "accepted_regions": "PASS" if regions_source is not None else "UNVERIFIED",
        },
    }


def design_bridge_json(bridge: dict) -> str:
    return json.dumps(bridge, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
