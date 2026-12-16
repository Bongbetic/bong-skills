"""Read-only inventory and guarded, project-pinned installation migration.

This module reads legacy files as bytes. It never imports or invokes a target's
scripts, and caller-supplied JSON is not an installation authority.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Generator, TypeGuard

try:
    import fcntl
except ImportError:
    fcntl = None

SCRIPT_VERSION = 10
SKILLS = ("setup-bong-skills", "bong-plan", "bong-prototype", "bong-triage", "bong-orchestrate", "bong-review")
SCRIPTS = ("bong_common.py", "bong_runtime.py", "bong_flow.py", "bong_tracker.py", "bong_worktree.py",
           "bong_decisions.py", "bong_hosts.py", "bong_authority.py", "bong_contract.py", "bong_acceptance.py",
           "bong_migrate.py")
REQUIRED_FILES = tuple(f"skills/{name}/SKILL.md" for name in SKILLS) + tuple(
    f"skills/setup-bong-skills/scripts/{name}" for name in SCRIPTS
) + tuple(f"skills/setup-bong-skills/references/{name}.md" for name in
          ("protocol", "host-tools", "context7", "human-decisions", "interview")) + tuple(
    f"skills/setup-bong-skills/templates/{name}" for name in
    ("AGENTS.md", "config.example.json", "design.md", "context.md", "principles.md", "rules.md")
) + ("skills/bong-review/references/depth.md",)
REQUIRED_FILES += ("skills/bong-plan/references/interview.md",)
REQUIRED_FILES += tuple(f"skills/bong-orchestrate/references/{name}.md" for name in
                        ("runtime", "escalation", "decisions", "learn"))
MANIFEST = ".generation-inventory.json"
MAX_FILES = 100_000


def _encoded(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_encoded(value)).hexdigest()


def _hash_file(path: Path) -> str:
    with path.open("rb") as source:
        digest = hashlib.sha256()
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _metadata_hash(path: Path) -> str | None:
    if path.is_symlink():
        raise ValueError(f"managed path is a symlink: {path}")
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError(f"managed path is not a regular file: {path}")
    return _hash_file(path)


def _write_json(path: Path, value: Any) -> None:
    _write_bytes(path, _encoded(value) + b"\n")


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _unlink_durable(path: Path) -> None:
    path.unlink(missing_ok=True)
    _sync_directory(path.parent)


def _write_bytes(path: Path, data: bytes) -> None:
    """Durably replace a file while preserving the supplied bytes exactly."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
        _sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field {key!r}")
        result[key] = value
    return result


def _parse_object(text: str | bytes) -> dict[str, Any]:
    result = json.loads(text, object_pairs_hook=_unique_fields)
    if not isinstance(result, dict):
        raise ValueError("expected a JSON object")
    return result


def _read_json(path: Path) -> dict[str, Any]:
    return _parse_object(path.read_bytes())


def inventory(candidate: Path) -> dict[str, Any]:
    """Hash the whole six-skill package; its files are never interpreted as Python."""
    root = Path(candidate).resolve(strict=True)
    files: dict[str, str] = {}
    for skill in SKILLS:
        directory = root / "skills" / skill
        if not directory.is_dir() or directory.is_symlink():
            raise ValueError(f"candidate is missing the {skill} directory")
        for path in sorted(directory.rglob("*")):
            if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
                continue  # Never stage interpreter caches.
            if path.is_symlink():
                raise ValueError(f"candidate contains a symlink: {path}")
            if path.is_file():
                rel = path.relative_to(root).as_posix()
                if path.name in {"bong_herdr.py", "herdr.md"}:
                    raise ValueError(f"candidate contains retired integration: {rel}")
                files[rel] = _hash_file(path)
                if len(files) > MAX_FILES:
                    raise ValueError("candidate file count exceeds the inventory limit")
    missing = sorted(set(REQUIRED_FILES) - files.keys())
    if missing:
        raise ValueError("candidate is incomplete: " + ", ".join(missing))
    return {"schema": 1, "version": SCRIPT_VERSION, "files": files}


def verify_generation(path: Path, expected: str) -> bool:
    """Verify all contents, including unexpected files, before loading any component."""
    try:
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            return False
        if any(p.is_symlink() or "__pycache__" in p.parts or p.suffix in {".pyc", ".pyo"}
               for p in (path / "skills").rglob("*")):
            return False
        data = _read_json(path / MANIFEST)
        if data.get("version") != SCRIPT_VERSION or _digest(data) != expected:
            return False
        return inventory(path) == data
    except (OSError, ValueError, UnicodeError, json.JSONDecodeError):
        return False


def _generation_id(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _activation_id(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def _valid_effects(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(item, dict) and all(isinstance(item.get(key), str) and item[key].strip()
                                       for key in ("kind", "reference")) for item in value
    )


def _pointer_matches(actual: Any, expected: Any) -> bool:
    if expected is None:
        return actual is None
    return isinstance(actual, dict) and type(actual.get("schema")) is int and actual == expected


def _immediate_backup_valid(runtime: Path, journal: dict[str, Any]) -> bool:
    """Validate the active generation's own backup without following its history recursively."""
    backup = runtime / "backups" / journal["activation_id"]
    if backup.is_symlink() or not backup.is_dir():
        return False
    config_path = backup / "config.json"
    previous_pointer_path = backup / "previous-pointer.json"
    previous_journal_path = backup / "previous-journal.json"
    if any(path.is_symlink() for path in (config_path, previous_pointer_path, previous_journal_path)):
        return False
    try:
        original = journal["original_config_hash"]
        if original is None:
            if config_path.exists():
                return False
        elif not config_path.is_file() or _hash_file(config_path) != original:
            return False
        previous = journal["previous"]
        if previous is None:
            return not previous_pointer_path.exists() and not previous_journal_path.exists()
        pointer_bytes, journal_bytes = previous_pointer_path.read_bytes(), previous_journal_path.read_bytes()
        if (hashlib.sha256(pointer_bytes).hexdigest() != journal["previous_pointer_hash"]
                or hashlib.sha256(journal_bytes).hexdigest() != journal["previous_journal_hash"]):
            return False
        pointer, prior = _parse_object(pointer_bytes), _parse_object(journal_bytes)
        if (not _pointer_matches(pointer, previous) or type(prior.get("schema")) is not int or prior["schema"] != 1
                or prior.get("phase") != "active" or prior.get("generation") != pointer.get("generation")
                or not _activation_id(prior.get("activation_id")) or prior.get("backup") != prior["activation_id"]
                or not _valid_effects(prior.get("effects"))):
            return False
        generation = pointer.get("generation")
        return bool(_generation_id(generation) and generation != journal["generation"]
                    and verify_generation(runtime / "generations" / generation, generation))
    except (OSError, ValueError, UnicodeError, KeyError, TypeError):
        return False


def _active_pair(runtime: Path, pointer: Any, journal: Any) -> bool:
    """An active pointer and journal must name the same completely verified generation."""
    if (not isinstance(pointer, dict) or type(pointer.get("schema")) is not int or pointer["schema"] != 1
            or not isinstance(journal, dict) or type(journal.get("schema")) is not int or journal["schema"] != 1
            or journal.get("phase") != "active" or not _valid_effects(journal.get("effects"))
            or not _activation_id(journal.get("activation_id")) or journal.get("backup") != journal["activation_id"]):
        return False
    keys = {"preview", "baseline", "original_config_hash", "translated_config_hash", "previous", "legacy",
            "previous_pointer_hash", "previous_journal_hash"}
    if (not keys.issubset(journal) or not _generation_id(journal["preview"])
            or not isinstance(journal["baseline"], dict) or not isinstance(journal["legacy"], bool)):
        return False
    original, translated = journal["original_config_hash"], journal["translated_config_hash"]
    if ((original is not None and not _generation_id(original)) or (translated is not None and not _generation_id(translated))
            or journal["baseline"].get(".bong/config.json") != original):
        return False
    previous = journal["previous"]
    if previous is None:
        if journal["previous_pointer_hash"] is not None or journal["previous_journal_hash"] is not None:
            return False
    elif (not isinstance(previous, dict) or type(previous.get("schema")) is not int or previous["schema"] != 1
          or not _generation_id(previous.get("generation")) or not _generation_id(journal["previous_pointer_hash"])
          or not _generation_id(journal["previous_journal_hash"])):
        return False
    generation = pointer.get("generation")
    return bool(_generation_id(generation) and journal.get("generation") == generation
                and verify_generation(runtime / "generations" / generation, generation)
                and _immediate_backup_valid(runtime, journal))


def _project_snapshot(project: Path) -> dict[str, str]:
    def fail_walk(error: OSError) -> None:
        raise ValueError(f"cannot inventory project directory: {error}") from error

    files: dict[str, str] = {}
    for base, directories, names in os.walk(project, followlinks=False, onerror=fail_walk):
        directory = Path(base)
        directories[:] = [name for name in directories
                          if name != ".git" and (directory / name) != project / ".bong" / "runtime"]
        for name in names:
            path = directory / name
            rel = path.relative_to(project).as_posix()
            if path.is_symlink():
                files[rel] = "symlink:" + os.readlink(path)
            elif path.is_file():
                files[rel] = _hash_file(path)
            else:
                raise ValueError(f"unsupported project entry: {rel}")
            if len(files) > MAX_FILES:
                raise ValueError("project file count exceeds the safe inventory limit")
        for name in directories:
            path = directory / name
            if path.is_symlink():
                files[path.relative_to(project).as_posix()] = "symlink:" + os.readlink(path)
    return files


def _runtime(project: Path) -> Path:
    return project / ".bong" / "runtime"


def _validate_layout(project: Path) -> None:
    """Never follow links in the managed installation area."""
    bong = project / ".bong"
    if bong.is_symlink():
        raise ValueError(".bong is a symlink; reconcile the managed location first")
    for name in ("scripts", "config.json", "state.json", "refs"):
        if (bong / name).is_symlink():
            raise ValueError(f"managed path {name} is a symlink; reconcile it first")
    runtime = bong / "runtime"
    if runtime.is_symlink():
        raise ValueError("runtime is a symlink; reconcile the managed location first")
    if runtime.exists():
        for path in runtime.rglob("*"):
            if path.is_symlink():
                raise ValueError("runtime contains a symlink; reconcile it first")


def _legacy(project: Path) -> tuple[bool, bool, bool]:
    scripts = project / ".bong" / "scripts"
    legacy = (scripts / "bong_herdr.py").exists()
    newer = False
    mixed = False
    if scripts.is_dir():
        versions: dict[str, int | None] = {}
        for path in scripts.glob("bong_*.py"):
            if path.is_symlink():
                raise ValueError("legacy managed scripts contain a symlink; reconcile it first")
            match = re.search(rb"(?m)^SCRIPT_VERSION\s*=\s*(\d+)\s*$", path.read_bytes())
            versions[path.name] = int(match.group(1)) if match else None
            if match and int(match.group(1)) > SCRIPT_VERSION:
                newer = True
            if match and int(match.group(1)) < SCRIPT_VERSION:
                legacy = True
        legacy_files = {"bong_flow.py", "bong_common.py", "bong_tracker.py", "bong_worktree.py", "bong_herdr.py"}
        mixed = set(versions) != legacy_files or any(v != 9 for v in versions.values())
    return legacy, newer, mixed


def _translated_config(project: Path, expected_hash: str | None) -> dict[str, Any] | None:
    path = project / ".bong" / "config.json"
    if expected_hash is None:
        if path.exists() or path.is_symlink():
            raise ValueError("project changed while preparing the preview")
        return None
    if path.is_symlink() or not path.is_file():
        raise ValueError("project changed while preparing the preview")
    contents = path.read_bytes()
    if hashlib.sha256(contents).hexdigest() != expected_hash:
        raise ValueError("project changed while preparing the preview")
    return _translate_config(_parse_object(contents))


def _translate_config(config: dict[str, Any]) -> dict[str, Any]:
    """Translate a captured config, without rereading a possibly changing target."""
    runtime = config.get("runtime", {})
    if not isinstance(runtime, dict):
        raise ValueError("legacy runtime configuration is missing or malformed")
    config["runtime"] = runtime
    mode = runtime.get("mode", "single")
    if not isinstance(mode, str):
        raise ValueError("unsupported legacy runtime mode; reconcile it first")
    mode = mode.lower()
    if mode == "herdr":
        runtime["mode"] = "single"
        runtime.pop("native_subagents", None)
    elif mode not in ("single", "subagents"):
        raise ValueError("unsupported legacy runtime mode; reconcile it first")
    else:
        runtime["mode"] = mode
    roles = config.pop("roles", None)
    if isinstance(roles, dict) and isinstance(roles.get("advisor"), dict):
        old = roles["advisor"]
        config["roles"] = {"advisor": {"enabled": False, **{
            key: old[key] for key in ("trigger_after_failures", "max_post_advisor_retries") if key in old
        }}}
    return config


def _restored_checkpoint_valid(runtime: Path, journal: dict[str, Any]) -> bool:
    if (type(journal.get("schema")) is not int or journal["schema"] != 1 or journal.get("phase") != "restored"
            or not _generation_id(journal.get("generation")) or not _activation_id(journal.get("activation_id"))
            or journal.get("previous") is not None or journal.get("effects") != []):
        return False
    try:
        _verified_backup(runtime, journal)
    except (OSError, ValueError, TypeError):
        return False
    return True


def preview(project: Path, candidate: Path) -> dict[str, Any]:
    """Describe a migration without creating a lock, staging area, or other file."""
    project = Path(project).resolve(strict=True)
    candidate = Path(candidate).resolve(strict=True)
    _validate_layout(project)
    manifest = inventory(candidate)
    project_files = _project_snapshot(project)
    legacy, newer, mixed = _legacy(project)
    runtime = _runtime(project)
    metadata: list[dict[str, Any] | None] = []
    metadata_hashes: list[str | None] = []
    invalid_metadata = False
    for name in ("current.json", "journal.json"):
        path = runtime / name
        if path.is_symlink():
            raise ValueError(f"managed path is a symlink: {path}")
        if not path.exists():
            metadata.append(None)
            metadata_hashes.append(None)
            continue
        if not path.is_file():
            raise ValueError(f"managed path is not a regular file: {path}")
        contents = path.read_bytes()
        metadata_hashes.append(hashlib.sha256(contents).hexdigest())
        try:
            metadata.append(_parse_object(contents))
        except (OSError, ValueError, UnicodeError):
            metadata.append(None)
            invalid_metadata = True
    pointer, journal = metadata
    generation = _digest(manifest)
    if newer:
        classification = "incompatible"
    elif invalid_metadata:
        classification = "recovery"
    elif pointer is not None:
        if not _active_pair(runtime, pointer, journal):
            classification = "recovery"
        else:
            classification = "current" if pointer["generation"] == generation else "upgrade"
    elif journal is not None and not _restored_checkpoint_valid(runtime, journal):
        classification = "recovery"
    elif mixed:
        classification = "mixed"
    else:
        classification = "legacy" if legacy else "fresh"
    config = (_translated_config(project, project_files.get(".bong/config.json"))
              if classification == "legacy" else None)
    basis = {"project": str(project), "candidate": str(candidate), "generation": generation,
             "project_files": project_files, "pointer": pointer, "journal": journal,
             "metadata_hashes": metadata_hashes, "translated_config": config, "classification": classification}
    recovery = None
    if isinstance(journal, dict) and _generation_id(journal.get("generation")) and _activation_id(journal.get("activation_id")):
        recovery = {key: journal.get(key) for key in ("generation", "activation_id", "phase")}
    return {"classification": classification, "legacy_present": legacy, "generation": generation,
            "fingerprint": _digest(basis), "managed_files": sorted(manifest["files"]),
            "project_file_count": len(project_files), "config_conversion": config is not None,
            "project_snapshot_digest": _digest(project_files), "pointer_hash": metadata_hashes[0],
            "journal_hash": metadata_hashes[1],
            "reconciliation_required": classification == "legacy", "candidate": str(candidate), "project": str(project),
            "recovery": recovery}


@contextmanager
def _lock(project: Path) -> Generator[None, None, None]:
    if fcntl is None:
        raise ValueError("installation locking is unavailable; use a supported trusted host")
    _validate_layout(project)
    runtime = _runtime(project)
    runtime.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(runtime / "migration.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def _authorize(project: Path, action: str, fingerprint: str, evidence: dict[str, Any],
               authorizer: Callable | None) -> None:
    if not isinstance(evidence, dict) or not all(evidence.get(key) == "settled" for key in
                                                 ("processes", "queued_launches", "worktrees")):
        raise ValueError("legacy processes, queued launches and worktrees must all be settled")
    if evidence.get("submission_rights_revoked") is not True or not all(
        isinstance(evidence.get(key), str) and evidence[key].strip() for key in ("actor", "evidence")
    ):
        raise ValueError("independent evidence of revoked submission rights is required")
    if not callable(authorizer) or authorizer(project, action, fingerprint, dict(evidence)) is not True:
        raise ValueError("trusted installation authorization and boundary verification are required")


def activate(project: Path, candidate: Path, fingerprint: str, evidence: dict[str, Any], *,
             installation_authorizer: Callable | None = None) -> dict[str, Any]:
    project, candidate = Path(project).resolve(strict=True), Path(candidate).resolve(strict=True)
    _authorize(project, "activate", fingerprint, evidence, installation_authorizer)
    initial = preview(project, candidate)
    if initial["fingerprint"] != fingerprint:
        raise ValueError("preview changed; obtain a fresh decision")
    if initial["classification"] == "current":
        return {"status": "active", "generation": initial["generation"], "changed": False,
                "activation_id": initial["recovery"]["activation_id"]}
    if initial["classification"] not in {"fresh", "legacy", "upgrade"}:
        raise ValueError("target is incompatible or requires recovery")
    with _lock(project):
        _authorize(project, "activate", fingerprint, evidence, installation_authorizer)
        if preview(project, candidate)["fingerprint"] != fingerprint:
            raise ValueError("target changed after preview")
        runtime = _runtime(project)
        manifest = inventory(candidate)
        generation = _digest(manifest)
        if generation != initial["generation"]:
            raise ValueError("candidate changed from the approved generation")
        pointer_path, journal_path = runtime / "current.json", runtime / "journal.json"
        if (_metadata_hash(pointer_path) != initial["pointer_hash"]
                or _metadata_hash(journal_path) != initial["journal_hash"]):
            raise ValueError("installation metadata changed after preview")
        pointer_bytes = pointer_path.read_bytes() if initial["pointer_hash"] is not None else None
        journal_bytes = journal_path.read_bytes() if initial["journal_hash"] is not None else None
        if ((hashlib.sha256(pointer_bytes).hexdigest() if pointer_bytes is not None else None) != initial["pointer_hash"]
                or (hashlib.sha256(journal_bytes).hexdigest() if journal_bytes is not None else None) != initial["journal_hash"]):
            raise ValueError("installation metadata changed during backup")
        previous = _parse_object(pointer_bytes) if pointer_bytes is not None else None
        previous_journal = _parse_object(journal_bytes) if journal_bytes is not None else None
        if previous is not None and not _active_pair(runtime, previous, previous_journal):
            raise ValueError("previous pointer and active journal cannot be verified")
        previous_pointer_bytes = pointer_bytes if previous is not None else None
        previous_journal_bytes = journal_bytes if previous is not None else None
        if previous is not None:
            if previous_pointer_bytes is None or previous_journal_bytes is None:
                raise ValueError("previous installation metadata is missing")
        baseline = _project_snapshot(project)
        if _digest(baseline) != initial["project_snapshot_digest"]:
            raise ValueError("project changed after the approved preview")
        old_config = project / ".bong" / "config.json"
        original_config = old_config.read_bytes() if old_config.exists() else None
        if ((hashlib.sha256(original_config).hexdigest() if original_config is not None else None)
                != baseline.get(".bong/config.json")):
            raise ValueError("project changed while capturing the approved configuration")
        translated = (_translate_config(_parse_object(original_config))
                      if initial["classification"] == "legacy" and original_config is not None else None)
        _validate_layout(project)
        if (_project_snapshot(project) != baseline or _metadata_hash(pointer_path) != initial["pointer_hash"]
                or _metadata_hash(journal_path) != initial["journal_hash"]):
            raise ValueError("project changed before the activation checkpoint")
        backup_id = uuid.uuid4().hex
        backup = runtime / "backups" / backup_id
        backup.mkdir(parents=True)
        _sync_directory(backup.parent)
        _sync_directory(runtime)
        if original_config is not None:
            _write_bytes(backup / "config.json", original_config)
        if previous_pointer_bytes is not None and previous_journal_bytes is not None:
            _write_bytes(backup / "previous-pointer.json", previous_pointer_bytes)
            _write_bytes(backup / "previous-journal.json", previous_journal_bytes)
        _validate_layout(project)
        if (_project_snapshot(project) != baseline or _metadata_hash(pointer_path) != initial["pointer_hash"]
                or _metadata_hash(journal_path) != initial["journal_hash"]):
            raise ValueError("project changed before the activation checkpoint")
        journal: dict[str, Any] = {"schema": 1, "phase": "preparing", "generation": generation,
                                   "activation_id": backup_id,
                                   "preview": fingerprint, "backup": backup_id, "previous": previous,
                                   "previous_pointer_hash": (hashlib.sha256(previous_pointer_bytes).hexdigest()
                                                             if previous_pointer_bytes is not None else None),
                                   "previous_journal_hash": (hashlib.sha256(previous_journal_bytes).hexdigest()
                                                             if previous_journal_bytes is not None else None),
                                   "baseline": baseline, "original_config_hash": (
                                       hashlib.sha256(original_config).hexdigest() if original_config is not None else None),
                                   "translated_config_hash": (hashlib.sha256(_encoded(translated) + b"\n").hexdigest()
                                                              if translated is not None else None),
                                   "legacy": initial["classification"] == "legacy", "effects": []}
        _write_json(runtime / "journal.json", journal)
        expected_journal_hash = _metadata_hash(journal_path)
        target = runtime / "generations" / generation
        staging = runtime / "generations" / f".staging-{uuid.uuid4().hex}"
        staging.mkdir(parents=True)
        for rel, expected in manifest["files"].items():
            source, destination = candidate / rel, staging / rel
            if source.is_symlink() or _hash_file(source) != expected:
                raise ValueError("candidate changed while staging; recovery is required")
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        _write_json(staging / MANIFEST, manifest)
        if not verify_generation(staging, generation):
            raise ValueError("staged generation failed its complete inventory")
        if target.exists():
            if not verify_generation(target, generation):
                raise ValueError("existing generation does not match its digest")
            shutil.rmtree(staging)
        else:
            os.replace(staging, target)

        def verify_switch_inputs(expected_snapshot: dict[str, str]) -> None:
            """Recheck the approved source, staged target and project under the installation boundary."""
            _authorize(project, "activate", fingerprint, evidence, installation_authorizer)
            _validate_layout(project)
            if (_metadata_hash(pointer_path) != initial["pointer_hash"]
                    or _metadata_hash(journal_path) != expected_journal_hash
                    or _read_json(journal_path) != journal):
                raise ValueError("installation metadata changed during staging; recovery is required")
            _verified_backup(runtime, journal)
            if _digest(inventory(candidate)) != initial["generation"]:
                raise ValueError("candidate changed from the approved generation during staging")
            if not verify_generation(target, initial["generation"]):
                raise ValueError("staged generation changed before the switch; recovery is required")
            _validate_layout(project)
            if _project_snapshot(project) != expected_snapshot:
                raise ValueError("project changed during staging; recovery is required")
            if (_metadata_hash(pointer_path) != initial["pointer_hash"]
                    or _metadata_hash(journal_path) != expected_journal_hash
                    or _read_json(journal_path) != journal):
                raise ValueError("installation metadata changed during staging; recovery is required")

        verify_switch_inputs(baseline)
        journal["phase"] = "switching"
        _write_json(runtime / "journal.json", journal)
        expected_journal_hash = _metadata_hash(journal_path)
        verify_switch_inputs(baseline)
        after_translation = dict(baseline)
        if translated is not None:
            translated_hash = journal.get("translated_config_hash")
            if not _generation_id(translated_hash):
                raise ValueError("translated configuration hash is invalid")
            _write_json(old_config, translated)
            after_translation[".bong/config.json"] = translated_hash
        verify_switch_inputs(after_translation)
        _write_json(runtime / "current.json", {"schema": 1, "generation": generation})
        if not verify_generation(target, generation):
            raise ValueError("activated generation failed verification; recovery is required")
        journal["phase"] = "reconciliation" if journal["legacy"] else "active"
        _write_json(runtime / "journal.json", journal)
        return {"status": journal["phase"], "generation": generation, "activation_id": backup_id, "changed": True}


def mark_effect(project: Path, kind: str, reference: str) -> None:
    """Called before a consequential action, including one whose outcome may be unknown."""
    if not all(isinstance(value, str) and value.strip() for value in (kind, reference)):
        raise ValueError("effect kind and reference are required")
    project = Path(project).resolve(strict=True)
    with _lock(project):
        path = _runtime(project) / "journal.json"
        journal = _read_json(path)
        pointer = _read_json(_runtime(project) / "current.json")
        if not _active_pair(_runtime(project), pointer, journal):
            raise ValueError("normal effects are disabled until activation and reconciliation finish")
        journal["effects"].append({"kind": kind, "reference": reference})
        _write_json(path, journal)


def _verified_backup(runtime: Path, journal: dict[str, Any]) -> tuple[Path, bytes | None, bytes | None]:
    backup_id = journal.get("backup")
    if not _activation_id(backup_id) or journal.get("activation_id") != backup_id:
        raise ValueError("backup identifier is missing or unsafe")
    backup = runtime / "backups" / backup_id
    if (not backup.is_dir() or "previous" not in journal or "previous_pointer_hash" not in journal
            or "previous_journal_hash" not in journal or "original_config_hash" not in journal
            or "translated_config_hash" not in journal):
        raise ValueError("backup inventory is missing")
    baseline = journal.get("baseline")
    if not isinstance(baseline, dict) or baseline.get(".bong/config.json") != journal.get("original_config_hash"):
        raise ValueError("original configuration inventory is missing or inconsistent")
    config_hash = journal.get("original_config_hash")
    config_backup = backup / "config.json"
    if config_hash is None:
        if config_backup.exists():
            raise ValueError("unexpected configuration backup requires reconciliation")
    elif not _generation_id(config_hash) or not config_backup.is_file() or _hash_file(config_backup) != config_hash:
        raise ValueError("verified original configuration backup is unavailable")
    previous = journal["previous"]
    pointer_hash, journal_hash = journal.get("previous_pointer_hash"), journal.get("previous_journal_hash")
    if previous is None:
        if (pointer_hash is not None or journal_hash is not None or (backup / "previous-pointer.json").exists()
                or (backup / "previous-journal.json").exists()):
            raise ValueError("ambiguous previous generation backup")
        return backup, None, None
    if not _generation_id(pointer_hash) or not _generation_id(journal_hash):
        raise ValueError("previous pointer or journal hash is missing")
    try:
        pointer_bytes = (backup / "previous-pointer.json").read_bytes()
        journal_bytes = (backup / "previous-journal.json").read_bytes()
        pointer = _parse_object(pointer_bytes)
        previous_journal = _parse_object(journal_bytes)
    except (OSError, ValueError, UnicodeError) as exc:
        raise ValueError("previous generation backup cannot be read") from exc
    if (hashlib.sha256(pointer_bytes).hexdigest() != pointer_hash
            or hashlib.sha256(journal_bytes).hexdigest() != journal_hash
            or pointer != previous or not _active_pair(runtime, pointer, previous_journal)):
        raise ValueError("previous pointer and active journal backup cannot be verified")
    return backup, pointer_bytes, journal_bytes


def _restore_previous_journal(path: Path, contents: bytes) -> None:
    """Last restore step: activate the exact prior journal only after its pointer."""
    _write_bytes(path, contents)


def _snapshot_matches(project: Path, journal: dict[str, Any], *, translated_only: bool = False) -> bool:
    baseline = journal.get("baseline")
    if not isinstance(baseline, dict):
        return False
    actual = _project_snapshot(project)
    config_rel = ".bong/config.json"
    original = baseline.get(config_rel)
    if original != journal.get("original_config_hash"):
        return False
    translated = journal.get("translated_config_hash")
    valid_config = {translated if translated is not None else original} if translated_only else {original}
    if not translated_only and translated is not None:
        valid_config.add(translated)
    return (actual.get(config_rel) in valid_config
            and {k: v for k, v in actual.items() if k != config_rel}
            == {k: v for k, v in baseline.items() if k != config_rel})


def recover(project: Path, action: str, evidence: dict[str, Any] | None = None, *,
            installation_authorizer: Callable | None = None) -> dict[str, Any]:
    project = Path(project).resolve(strict=True)
    if action not in {"restore", "resume"}:
        raise ValueError("recovery action must be restore or resume")
    _validate_layout(project)
    runtime = _runtime(project)
    journal = _read_json(runtime / "journal.json")
    generation = journal.get("generation")
    activation_id = journal.get("activation_id")
    translated = journal.get("translated_config_hash")
    if (type(journal.get("schema")) is not int or journal["schema"] != 1 or not _generation_id(generation)
            or not _activation_id(activation_id) or journal.get("backup") != activation_id
            or not _generation_id(journal.get("preview")) or not isinstance(evidence, dict)
            or evidence.get("generation") != generation or evidence.get("activation_id") != activation_id
            or not isinstance(journal.get("legacy"), bool) or "translated_config_hash" not in journal
            or (translated is not None and not _generation_id(translated))
            or not _valid_effects(journal.get("effects"))):
        raise ValueError("recovery evidence does not identify the current valid generation")
    if journal.get("phase") not in {"preparing", "switching", "reconciliation", "active", "restoring"}:
        raise ValueError("this generation has no recoverable operation")
    _authorize(project, action, str(journal.get("preview", "")), evidence or {}, installation_authorizer)
    with _lock(project):
        current = _read_json(runtime / "journal.json")
        if current != journal:
            raise ValueError("recovery journal changed; inspect it again")
        _authorize(project, action, str(journal.get("preview", "")), evidence or {}, installation_authorizer)
        if action == "resume":
            if journal["phase"] not in {"switching", "reconciliation"}:
                raise ValueError("this transition cannot be resumed")
            if journal["effects"]:
                raise ValueError("possible new-work effects require reconciliation before resumption")
            if not verify_generation(runtime / "generations" / generation, generation):
                raise ValueError("complete staged generation cannot be verified")
            pointer = _read_json(runtime / "current.json")
            if not _pointer_matches(pointer, {"schema": 1, "generation": generation}):
                raise ValueError("active pointer and staged generation disagree")
            _verified_backup(runtime, journal)
            if not _snapshot_matches(project, journal, translated_only=True):
                raise ValueError("intervening project changes require reconciliation")
            if journal.get("legacy") and (evidence or {}).get("work_reconciled") is not True:
                raise ValueError("legacy work and approvals require explicit reconciliation")
            journal["phase"] = "active"
            _write_json(runtime / "journal.json", journal)
            return {"status": "active", "generation": generation}
        if journal.get("effects"):
            raise ValueError("possible new-work effects require reconciliation before restoration")
        restore_from = journal.get("restore_from") if journal["phase"] == "restoring" else journal["phase"]
        if restore_from not in {"preparing", "switching", "reconciliation", "active"}:
            raise ValueError("original restore phase is missing or invalid")
        target = runtime / "generations" / generation
        if (restore_from != "preparing" or target.exists()) and not verify_generation(target, generation):
            raise ValueError("new generation changed or is missing; reconcile before restoration")
        backup, previous_pointer_bytes, previous_journal_bytes = _verified_backup(runtime, journal)
        previous = journal["previous"]
        pointer_path = runtime / "current.json"
        pointer = _read_json(pointer_path) if pointer_path.exists() else None
        new_pointer = {"schema": 1, "generation": generation}
        allowed = (new_pointer,) if journal["phase"] in {"active", "reconciliation"} else (new_pointer, previous)
        if not any(_pointer_matches(pointer, expected) for expected in allowed):
            raise ValueError("current pointer does not match the interrupted transition")
        if not _snapshot_matches(project, journal):
            raise ValueError("intervening project changes require reconciliation")
        baseline = journal["baseline"]
        config_rel = ".bong/config.json"
        old_config_hash = baseline.get(config_rel)
        config_backup = backup / "config.json"
        if old_config_hash is not None:
            if not config_backup.is_file() or _hash_file(config_backup) != old_config_hash:
                raise ValueError("verified original configuration backup is unavailable")
        journal["restore_from"] = restore_from
        journal["phase"] = "restoring"
        _write_json(runtime / "journal.json", journal)
        if old_config_hash is not None:
            _write_bytes(project / config_rel, config_backup.read_bytes())
        else:
            _unlink_durable(project / config_rel)
        if previous is None:
            _unlink_durable(pointer_path)
            journal["phase"] = "restored"
            _write_json(runtime / "journal.json", journal)
        else:
            if previous_pointer_bytes is None or previous_journal_bytes is None:
                raise ValueError("previous generation backup is missing")
            _write_bytes(pointer_path, previous_pointer_bytes)
            _restore_previous_journal(runtime / "journal.json", previous_journal_bytes)
        return {"status": "restored", "generation": previous}


def add_migration_commands(subparsers: Any) -> None:
    parser = subparsers.add_parser("migrate", help="Preview, activate or recover a pinned installation")
    commands = parser.add_subparsers(dest="migration_command", required=True)
    show = commands.add_parser("preview")
    show.add_argument("--candidate", type=Path, required=True)
    switch = commands.add_parser("activate")
    switch.add_argument("--candidate", type=Path, required=True)
    switch.add_argument("--fingerprint", required=True)
    switch.add_argument("--evidence", required=True, help="Structured observation JSON; never an authorization")
    recovery = commands.add_parser("recover")
    recovery.add_argument("action", choices=("resume", "restore"))
    recovery.add_argument("--evidence", required=True)


def handle_migration(args: Any, *, installation_authorizer: Callable | None = None) -> dict[str, Any]:
    project = args.repo or Path.cwd()
    if args.migration_command == "preview":
        return preview(project, args.candidate)
    evidence = _parse_object(args.evidence)
    if args.migration_command == "activate":
        return activate(project, args.candidate, args.fingerprint, evidence,
                        installation_authorizer=installation_authorizer)
    return recover(project, args.action, evidence, installation_authorizer=installation_authorizer)
