"""Coordinator-owned authority with a mandatory trusted protection boundary.

The library does not establish operating-system isolation by itself. Creation
and opening require a host-controlled verifier, never configuration or a worker
assertion. Callbacks must be local, bounded checks over already captured facts;
they must not call a host or remote service while a SQLite transaction is open.
Settlement requires a second trusted callback. Fixture verifiers are
useful for tests but do not qualify any live host, database, or operation.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sqlite3
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path

from bong_decisions import decide
from bong_contract import contained_path, selector_matches, validate_selector

SCRIPT_VERSION = 10


class AuthorityError(RuntimeError):
    """An authority or evidence requirement is absent, stale, or conflicting."""


def _json(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise AuthorityError("input is not deterministic JSON") from exc


def _fingerprint(value):
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def intent_set_fingerprint(intents):
    return _fingerprint(intents)


def command_fingerprint(project_id, parent, assignment, args, cwd, policy_revision):
    return _fingerprint({"project": project_id, "parent": parent, "assignment": assignment,
                         "args": args, "cwd": cwd, "policy_revision": policy_revision})


def effect_fingerprint(project_id, parent, operation_id, kind, payload):
    return _fingerprint({"project": project_id, "parent": parent, "operation_id": operation_id,
                         "kind": kind, "payload": payload})


def work_fingerprint(project_id, parent, assignment, attempt_key, checkout, base, phase, actions, selectors, files):
    return _fingerprint({"project": project_id, "parent": parent, "assignment": assignment, "attempt_key": attempt_key,
                         "checkout": checkout, "base": base, "phase": phase, "actions": list(actions),
                         "selectors": list(selectors), "files": list(files)})


def policy_fingerprint(project_id, policy_revision, rules_status, rules_fingerprint):
    return _fingerprint({"project": project_id, "policy_revision": policy_revision,
                         "rules_status": rules_status, "rules_fingerprint": rules_fingerprint})


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _require_texts(*values):
    if not all(_text(value) for value in values):
        raise AuthorityError("missing or invalid identifier")


def _time(value):
    if not isinstance(value, str):
        raise AuthorityError("timestamp must be timezone-aware ISO 8601")
    try:
        result = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError("timezone is required")
        return result
    except (ValueError, OverflowError) as exc:
        raise AuthorityError("timestamp must be timezone-aware ISO 8601") from exc


def _within(path, root):
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _authenticate_actor(verifier, actor_id, repo, authority_path):
    if not _text(actor_id) or not callable(verifier):
        raise AuthorityError("trusted owner identity verifier is required")
    try:
        valid = verifier(actor_id, repo, authority_path) is True
    except Exception as exc:
        raise AuthorityError("owner identity verification failed") from exc
    if not valid:
        raise AuthorityError("owner identity is unverified")


def _mark_effect(marker, repo, kind, reference):
    if not callable(marker):
        raise AuthorityError("trusted migration effect marker is required")
    try:
        result = marker(repo, kind, reference)
    except Exception as exc:
        raise AuthorityError("migration effect marker failed") from exc
    if result is not True:
        raise AuthorityError("migration effect was not durably marked")


def _check_boundary(repo_root, authority_path, common_dir, verifier, *, existing):
    if not callable(verifier):
        raise AuthorityError("trusted protection verifier is required")
    repo = Path(repo_root).resolve(strict=True)
    common = Path(common_dir).resolve(strict=True)
    original = Path(authority_path)
    if not original.is_absolute() or original.is_symlink():
        raise AuthorityError("authority path must be absolute and not a symlink")
    path = original.resolve(strict=existing)
    if _within(path, repo) or _within(path, common):
        raise AuthorityError("authority must be outside repository and common directory")
    directory = path.parent.stat()
    if not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid() or directory.st_mode & 0o077:
        raise AuthorityError("authority directory must be owner-only")
    if existing:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise AuthorityError("authority file must be owner-only")
    try:
        valid = verifier(repo, path, common) is True
    except Exception as exc:
        raise AuthorityError("protection verification failed") from exc
    if not valid:
        raise AuthorityError("outside-worker protection and repository binding are unverified")
    return repo, path, common


_SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE approvals(id TEXT PRIMARY KEY, project TEXT NOT NULL, parent TEXT NOT NULL,
 fingerprint TEXT NOT NULL, actor TEXT NOT NULL, active INTEGER NOT NULL);
CREATE TABLE parent_bindings(project TEXT NOT NULL, publication_key TEXT NOT NULL,
 parent_id TEXT NOT NULL, PRIMARY KEY(project, publication_key), UNIQUE(project, parent_id));
CREATE TABLE intents(project TEXT NOT NULL, parent TEXT NOT NULL, local_ref TEXT NOT NULL,
 fingerprint TEXT NOT NULL, content TEXT NOT NULL, ticket_id TEXT, approval_id TEXT NOT NULL,
 PRIMARY KEY(project,parent,local_ref), UNIQUE(project,parent,ticket_id));
CREATE TABLE grants(id TEXT PRIMARY KEY, kind TEXT NOT NULL, project TEXT NOT NULL, parent TEXT NOT NULL,
 fingerprint TEXT NOT NULL, approval_id TEXT NOT NULL, starts_at TEXT NOT NULL, expires_at TEXT NOT NULL,
 active INTEGER NOT NULL, FOREIGN KEY(approval_id) REFERENCES approvals(id));
CREATE TABLE policies(project TEXT PRIMARY KEY, revision TEXT NOT NULL, rules_status TEXT NOT NULL,
 rules_fingerprint TEXT NOT NULL, approval_id TEXT NOT NULL, FOREIGN KEY(approval_id) REFERENCES approvals(id));
CREATE TABLE operations(project TEXT NOT NULL, parent TEXT NOT NULL, operation_id TEXT NOT NULL,
 kind TEXT NOT NULL, payload TEXT NOT NULL, fingerprint TEXT NOT NULL, generation INTEGER NOT NULL,
 state TEXT NOT NULL, outcome TEXT, proof TEXT, PRIMARY KEY(project,parent,operation_id));
CREATE TABLE attempts(project TEXT NOT NULL, parent TEXT NOT NULL, assignment TEXT NOT NULL,
 attempt_key TEXT NOT NULL, generation INTEGER NOT NULL, fingerprint TEXT NOT NULL, checkout TEXT NOT NULL,
 base TEXT NOT NULL, phase TEXT NOT NULL, actions TEXT NOT NULL, selectors TEXT NOT NULL, groups_json TEXT NOT NULL,
 user_capacity INTEGER NOT NULL, host_capacity INTEGER NOT NULL, isolation INTEGER NOT NULL,
 resources_complete INTEGER NOT NULL, state TEXT NOT NULL, proof TEXT,
 PRIMARY KEY(project,parent,assignment,attempt_key), UNIQUE(project,attempt_key));
CREATE TABLE events(project TEXT NOT NULL, assignment TEXT NOT NULL, attempt_key TEXT NOT NULL,
 event_id TEXT NOT NULL, payload TEXT NOT NULL, fingerprint TEXT NOT NULL, generation INTEGER NOT NULL,
 PRIMARY KEY(project,assignment,attempt_key,event_id));
CREATE TABLE quarantined_events(project TEXT NOT NULL, assignment TEXT NOT NULL, attempt_key TEXT NOT NULL,
 event_id TEXT NOT NULL, fingerprint TEXT NOT NULL, payload TEXT NOT NULL, reported_generation TEXT NOT NULL,
 UNIQUE(project,assignment,attempt_key,event_id,fingerprint,reported_generation));
CREATE TABLE transfers(project TEXT NOT NULL, transfer_id TEXT NOT NULL, recipient TEXT NOT NULL,
 generation INTEGER NOT NULL, scope_fingerprint TEXT NOT NULL, details TEXT NOT NULL, state TEXT NOT NULL, ack_proof TEXT, grant_id TEXT NOT NULL,
 PRIMARY KEY(project,transfer_id));
"""


class Authority:
    def __init__(self, repo_root, authority_path, common_dir, verifier, settlement_verifier=None, effect_marker=None, actor_id=None, verify_actor=None):
        self.repo_root = repo_root
        self.authority_path = authority_path
        self.common_dir = common_dir
        self._verifier = verifier
        self._settlement_verifier = settlement_verifier
        self._effect_marker = effect_marker
        self._actor_id = actor_id
        self._verify_actor = verify_actor
        with self._connection() as db:
            meta = dict(db.execute("SELECT key,value FROM meta"))
        if meta.get("version") != "1" or meta.get("common_dir") != str(common_dir):
            raise AuthorityError("authority version or common directory mismatch")
        if not _text(meta.get("project_id")):
            raise AuthorityError("authority project identity is missing")
        self.project_id = meta["project_id"]

    @classmethod
    def create(cls, repo_root, authority_path, project_id, owner, common_dir, *, verify_boundary, verify_settlement=None, effect_marker=None, verify_actor=None):
        _require_texts(project_id, owner)
        repo, path, common = _check_boundary(repo_root, authority_path, common_dir, verify_boundary, existing=False)
        _authenticate_actor(verify_actor, owner, repo, path)
        _mark_effect(effect_marker, repo, "authority_create", project_id)
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            fd = os.open(path, flags, 0o600)
            os.close(fd)
            db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None)
            try:
                db.executescript(_SCHEMA)
                db.executemany("INSERT INTO meta(key,value) VALUES (?,?)", [
                    ("version", "1"), ("project_id", project_id), ("common_dir", str(common)),
                    ("owner", owner), ("generation", "1"), ("paused", "0")])
            finally:
                db.close()
        except (OSError, sqlite3.Error) as exc:
            raise AuthorityError("authority initialization failed; preserve and reconcile its path") from exc
        return cls(repo, path, common, verify_boundary, verify_settlement, effect_marker, owner, verify_actor)

    @classmethod
    def open_existing(cls, repo_root, *, authority_path=None, verify_boundary=None, verify_settlement=None, effect_marker=None, actor_id=None, verify_actor=None):
        if authority_path is None or not callable(verify_boundary):
            raise AuthorityError("existing protected path and trusted verifier are required")
        path = Path(authority_path)
        if not path.exists():
            raise AuthorityError("authority is missing; recovery never creates a second store")
        # The verifier receives the claimed common directory and must establish its
        # actual relationship to the supplied checkout before any managed write.
        if path.is_symlink():
            raise AuthorityError("authority path is a symlink")
        try:
            db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                row = db.execute("SELECT value FROM meta WHERE key='common_dir'").fetchone()
            finally:
                db.close()
        except (OSError, sqlite3.Error) as exc:
            raise AuthorityError("cannot read existing authority metadata") from exc
        if row is None:
            raise AuthorityError("authority common-directory binding is missing")
        repo, path, common = _check_boundary(repo_root, path, row[0], verify_boundary, existing=True)
        _authenticate_actor(verify_actor, actor_id, repo, path)
        return cls(repo, path, common, verify_boundary, verify_settlement, effect_marker, actor_id, verify_actor)

    @contextlib.contextmanager
    def _connection(self):
        _check_boundary(self.repo_root, self.authority_path, self.common_dir, self._verifier, existing=True)
        try:
            db = sqlite3.connect(self.authority_path.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=10)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            try:
                yield db
            finally:
                db.close()
        except sqlite3.Error as exc:
            raise AuthorityError("protected authority unavailable") from exc

    @contextlib.contextmanager
    def _transaction(self, generation, *, allow_paused=False, readonly=False):
        _authenticate_actor(self._verify_actor, self._actor_id, self.repo_root, self.authority_path)
        with self._connection() as preliminary:
            initial = dict(preliminary.execute("SELECT key,value FROM meta"))
        if initial.get("owner") != self._actor_id or type(generation) is not int or str(generation) != initial.get("generation"):
            raise AuthorityError("caller is not the current owner generation")
        if not readonly:
            _mark_effect(self._effect_marker, self.repo_root, "authority_mutation", str(generation))
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                meta = dict(db.execute("SELECT key,value FROM meta"))
                if meta.get("owner") != self._actor_id or type(generation) is not int or str(generation) != meta.get("generation"):
                    raise AuthorityError("stale owner generation")
                if meta.get("paused") != "0" and not allow_paused:
                    raise AuthorityError("owner transfer is paused")
                yield db
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def _project(self, project_id):
        if project_id != self.project_id:
            raise AuthorityError("project identity mismatch")

    def owner_record(self):
        with self._connection() as db:
            meta = dict(db.execute("SELECT key,value FROM meta"))
        return {"project_id": self.project_id, "owner": meta["owner"],
                "generation": int(meta["generation"]), "paused": meta["paused"] != "0"}

    def owner_generation(self):
        return self.owner_record()["generation"]

    def require_owner(self, generation):
        with self._transaction(generation, readonly=True):
            return {"owner_generation": generation}

    def _parent(self, db, project, parent):
        row = db.execute("SELECT parent_id FROM parent_bindings WHERE project=? AND publication_key=?", (project, parent)).fetchone()
        return row[0] if row else parent

    def _approval(self, db, approval_id, project, parent, fingerprint):
        row = db.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
        if (row is None or not row["active"] or row["project"] != project
                or row["parent"] != parent or row["fingerprint"] != fingerprint):
            raise AuthorityError("current matching protected approval is required")

    def record_approval(self, project_id, parent, approval_id, scope_fingerprint, actor, owner_generation):
        self._project(project_id)
        _require_texts(parent, approval_id, scope_fingerprint, actor)
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            values = (project_id, parent, scope_fingerprint, actor, 1)
            row = db.execute("SELECT project,parent,fingerprint,actor,active FROM approvals WHERE id=?", (approval_id,)).fetchone()
            if row is not None:
                if tuple(row) != values:
                    raise AuthorityError("approval identifier conflicts with protected history")
                return {"state": "already_recorded", "approval_id": approval_id}
            db.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?)", (approval_id, *values))
            return {"state": "recorded", "approval_id": approval_id}

    def revoke_approval(self, project_id, approval_id, owner_generation):
        self._project(project_id)
        with self._transaction(owner_generation) as db:
            cursor = db.execute("UPDATE approvals SET active=0 WHERE project=? AND id=?", (project_id, approval_id))
            if cursor.rowcount != 1:
                raise AuthorityError("approval not found")

    def save_intents(self, project_id, parent, intents, owner_generation, *, approval):
        self._project(project_id)
        if not isinstance(intents, dict) or not intents:
            raise AuthorityError("approved intent set is empty or invalid")
        prepared = []
        for local_ref, item in intents.items():
            if not _text(local_ref) or not isinstance(item, dict) or not isinstance(item.get("content"), dict):
                raise AuthorityError("invalid intent")
            content = _json(item["content"])
            if item.get("fingerprint") != hashlib.sha256(content.encode("utf-8")).hexdigest():
                raise AuthorityError("intent fingerprint does not match content")
            prepared.append((local_ref, item["fingerprint"], content))
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            self._approval(db, approval, project_id, parent, intent_set_fingerprint(intents))
            old = db.execute("SELECT local_ref,fingerprint,content FROM intents WHERE project=? AND parent=?", (project_id, parent)).fetchall()
            if old:
                if sorted(map(tuple, old)) != sorted(prepared):
                    raise AuthorityError("approved intent set conflicts with protected history")
                db.execute("UPDATE intents SET approval_id=? WHERE project=? AND parent=?", (approval, project_id, parent))
                return {"state": "already_recorded", "count": len(prepared)}
            db.executemany("INSERT INTO intents(project,parent,local_ref,fingerprint,content,approval_id) VALUES (?,?,?,?,?,?)",
                           [(project_id, parent, *item, approval) for item in prepared])
            return {"state": "recorded", "count": len(prepared)}

    def bind_parent(self, project_id, publication_key, parent_id, owner_generation):
        self._project(project_id)
        _require_texts(publication_key, parent_id)
        with self._transaction(owner_generation) as db:
            row = db.execute("SELECT parent_id FROM parent_bindings WHERE project=? AND publication_key=?", (project_id, publication_key)).fetchone()
            if row:
                if row[0] != parent_id:
                    raise AuthorityError("publication key is already bound to another parent")
                return {"state": "already_recorded", "parent": parent_id}
            if db.execute("SELECT 1 FROM attempts WHERE project=? AND parent=?", (project_id, publication_key)).fetchone():
                raise AuthorityError("cannot rebind a parent with attempts")
            if db.execute("SELECT 1 FROM operations WHERE project=? AND parent=? AND state!='completed'", (project_id, publication_key)).fetchone():
                raise AuthorityError("cannot rebind while an effect is unresolved")
            db.execute("UPDATE grants SET active=0 WHERE project=? AND parent=?", (project_id, publication_key))
            for table in ("approvals", "intents", "grants", "operations"):
                db.execute(f"UPDATE {table} SET parent=? WHERE project=? AND parent=?", (parent_id, project_id, publication_key))
            db.execute("INSERT INTO parent_bindings VALUES (?,?,?)", (project_id, publication_key, parent_id))
            return {"state": "recorded", "parent": parent_id}

    def bind_ticket(self, project_id, parent, local_ref, ticket_id, observed_fingerprint, owner_generation):
        self._project(project_id)
        _require_texts(parent, local_ref, ticket_id, observed_fingerprint)
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            row = db.execute("SELECT i.fingerprint,i.ticket_id FROM intents i JOIN approvals a ON a.id=i.approval_id WHERE i.project=? AND i.parent=? AND i.local_ref=? AND a.active=1", (project_id, parent, local_ref)).fetchone()
            if row is None or row["fingerprint"] != observed_fingerprint:
                raise AuthorityError("tracker readback does not match approved intent")
            if row["ticket_id"] is not None:
                if row["ticket_id"] != ticket_id:
                    raise AuthorityError("intent already bound to a different ticket")
                return {"state": "already_recorded", "ticket_id": ticket_id}
            db.execute("UPDATE intents SET ticket_id=? WHERE project=? AND parent=? AND local_ref=?", (ticket_id, project_id, parent, local_ref))
            return {"state": "recorded", "ticket_id": ticket_id}

    def load_intent(self, project_id, parent, ticket_id):
        self._project(project_id)
        with self._connection() as db:
            parent = self._parent(db, project_id, parent)
            row = db.execute("SELECT i.local_ref,i.ticket_id,i.fingerprint,i.content FROM intents i JOIN approvals a ON a.id=i.approval_id WHERE i.project=? AND i.parent=? AND i.ticket_id=? AND a.active=1", (project_id, parent, ticket_id)).fetchone()
        if row is None:
            return None
        return {"local_ref": row["local_ref"], "ticket_id": row["ticket_id"],
                "fingerprint": row["fingerprint"], "content": json.loads(row["content"])}

    def lookup_local_ref(self, project_id, parent, ticket_id):
        row = self.load_intent(project_id, parent, ticket_id)
        return None if row is None else row["local_ref"]

    def load_intent_by_ref(self, project_id, parent, local_ref):
        """Return the protected current intent, including before ticket binding."""
        self._project(project_id)
        _require_texts(parent, local_ref)
        with self._connection() as db:
            parent = self._parent(db, project_id, parent)
            row = db.execute("SELECT i.local_ref,i.ticket_id,i.fingerprint,i.content,i.approval_id FROM intents i JOIN approvals a ON a.id=i.approval_id WHERE i.project=? AND i.parent=? AND i.local_ref=? AND a.active=1", (project_id, parent, local_ref)).fetchone()
        if row is None:
            return None
        return {"local_ref": row["local_ref"], "ticket_id": row["ticket_id"], "approval_id": row["approval_id"],
                "fingerprint": row["fingerprint"], "content": json.loads(row["content"])}

    def lookup_ticket_id(self, project_id, parent, local_ref):
        row = self.load_intent_by_ref(project_id, parent, local_ref)
        return None if row is None else row["ticket_id"]

    def lookup_managed_ticket(self, project_id, parent, ticket_id):
        """Find a binding even if its protected approval was withdrawn."""
        self._project(project_id)
        _require_texts(parent, ticket_id)
        with self._connection() as db:
            parent = self._parent(db, project_id, parent)
            row = db.execute("SELECT i.local_ref,i.ticket_id,i.fingerprint,i.content,a.active FROM intents i "
                             "JOIN approvals a ON a.id=i.approval_id WHERE i.project=? AND i.parent=? AND i.ticket_id=?",
                             (project_id, parent, ticket_id)).fetchone()
        if row is None:
            return None
        return {"local_ref": row["local_ref"], "ticket_id": row["ticket_id"], "fingerprint": row["fingerprint"],
                "content": json.loads(row["content"]), "active": bool(row["active"])}

    def load_parent_intents(self, project_id, parent):
        """Return the complete current approved intent set and its bindings."""
        self._project(project_id)
        _require_texts(parent)
        with self._connection() as db:
            parent = self._parent(db, project_id, parent)
            rows = db.execute("SELECT i.local_ref,i.ticket_id,i.fingerprint,i.content,i.approval_id,a.active FROM intents i JOIN approvals a ON a.id=i.approval_id WHERE i.project=? AND i.parent=?", (project_id, parent)).fetchall()
        if not rows or any(not row["active"] for row in rows):
            raise AuthorityError("current complete approved intent set is required")
        return {row["local_ref"]: {"local_ref": row["local_ref"], "ticket_id": row["ticket_id"],
                                   "fingerprint": row["fingerprint"], "content": json.loads(row["content"]),
                                   "approval_id": row["approval_id"]} for row in rows}

    def _record_grant(self, db, project, parent, grant_id, kind, fingerprint, approval_id, starts_at, expires_at):
        _require_texts(grant_id, approval_id)
        if _time(starts_at) >= _time(expires_at):
            raise AuthorityError("invalid grant time interval")
        self._approval(db, approval_id, project, parent, fingerprint)
        values = (kind, project, parent, fingerprint, approval_id, starts_at, expires_at, 1)
        row = db.execute("SELECT kind,project,parent,fingerprint,approval_id,starts_at,expires_at,active FROM grants WHERE id=?", (grant_id,)).fetchone()
        if row:
            if tuple(row) != values:
                raise AuthorityError("grant identifier conflicts with protected history")
            return {"state": "already_recorded", "grant_id": grant_id}
        db.execute("INSERT INTO grants VALUES (?,?,?,?,?,?,?,?,?)", (grant_id, *values))
        return {"state": "recorded", "grant_id": grant_id}

    def _grant(self, db, project, parent, grant_id, kind, fingerprint):
        row = db.execute("SELECT * FROM grants WHERE id=?", (grant_id,)).fetchone()
        if (row is None or not row["active"] or row["project"] != project or row["parent"] != parent
                or row["kind"] != kind or row["fingerprint"] != fingerprint):
            raise AuthorityError("current exact protected grant is required")
        now = datetime.now(timezone.utc)
        if not _time(row["starts_at"]) <= now < _time(row["expires_at"]):
            raise AuthorityError("grant is not current")
        self._approval(db, row["approval_id"], project, parent, fingerprint)

    def record_work_grant(self, project_id, parent, assignment, attempt_key, checkout, base, phase, actions, selectors, files, grant_id, owner_generation, *, approval_id, starts_at, expires_at):
        self._project(project_id)
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            fingerprint = work_fingerprint(project_id, parent, assignment, attempt_key, checkout, base, phase, actions, selectors, files)
            return self._record_grant(db, project_id, parent, grant_id, "work", fingerprint, approval_id, starts_at, expires_at)

    def record_effect_grant(self, project_id, parent, operation_id, kind, payload, grant_id, owner_generation, *, approval_id, starts_at, expires_at):
        self._project(project_id)
        _require_texts(parent, operation_id, kind)
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            return self._record_grant(db, project_id, parent, grant_id, "effect",
                effect_fingerprint(project_id, parent, operation_id, kind, payload), approval_id, starts_at, expires_at)

    def record_command_grant(self, project_id, parent, assignment, args, cwd, policy_revision, grant_id, owner_generation, *, approval_id, starts_at, expires_at):
        self._project(project_id)
        _require_texts(parent, assignment, cwd, policy_revision)
        if not isinstance(args, list) or not args or not all(_text(arg) for arg in args):
            raise AuthorityError("exact argument vector is required")
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            return self._record_grant(db, project_id, parent, grant_id, "command",
                command_fingerprint(project_id, parent, assignment, args, cwd, policy_revision), approval_id, starts_at, expires_at)

    def load_command_grant(self, project_id, parent, assignment, args, cwd, policy_revision, owner_generation):
        self._project(project_id)
        with self._transaction(owner_generation, readonly=True) as db:
            parent = self._parent(db, project_id, parent)
            self._require_policy(db, project_id, policy_revision)
            fingerprint = command_fingerprint(project_id, parent, assignment, args, cwd, policy_revision)
            for row in db.execute("SELECT id FROM grants WHERE project=? AND parent=? AND kind='command' AND fingerprint=? AND active=1", (project_id, parent, fingerprint)):
                try:
                    self._grant(db, project_id, parent, row[0], "command", fingerprint)
                    return row[0]
                except AuthorityError:
                    continue
            return None

    def require_command(self, project_id, parent, assignment, args, cwd, policy_revision, grant, owner_generation):
        self._project(project_id)
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            self._require_policy(db, project_id, policy_revision)
            fingerprint = command_fingerprint(project_id, parent, assignment, args, cwd, policy_revision)
            self._grant(db, project_id, parent, grant, "command", fingerprint)
            operation_id = "command-" + uuid.uuid4().hex
            payload = {"assignment": assignment, "args": args, "cwd": cwd, "policy_revision": policy_revision}
            db.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?,?)", (project_id, parent, operation_id,
                       "command", _json(payload), _fingerprint(payload), owner_generation, "pending", None, None))
            return {"state": "new", "operation_id": operation_id, "parent": parent}

    def begin_operation(self, project_id, parent, operation_id, kind, payload, owner_generation, *, grant_id, decision_snapshot=None, work_grant_id=None):
        self._project(project_id)
        _require_texts(parent, operation_id, kind)
        encoded, payload_hash = _json(payload), _fingerprint(payload)
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            row = db.execute("SELECT kind,payload,fingerprint,state FROM operations WHERE project=? AND parent=? AND operation_id=?", (project_id, parent, operation_id)).fetchone()
            if row:
                if row["kind"] != kind or row["payload"] != encoded or row["fingerprint"] != payload_hash:
                    raise AuthorityError("operation identifier conflicts with protected history")
                if row["state"] != "prepared":
                    return {"state": row["state"], "operation_id": operation_id}
                if kind == "launch":
                    self._recheck_launch(db, project_id, parent, payload, owner_generation, decision_snapshot, work_grant_id)
                fingerprint = effect_fingerprint(project_id, parent, operation_id, kind, payload)
                self._grant(db, project_id, parent, grant_id, "effect", fingerprint)
                db.execute("UPDATE operations SET state='pending' WHERE project=? AND parent=? AND operation_id=?", (project_id, parent, operation_id))
                return {"state": "new", "operation_id": operation_id}
            if kind == "launch":
                raise AuthorityError("launch must have an atomic reservation")
            if kind in ("create-parent", "create-assignment", "create-proposal"):
                def identity(value):
                    if kind == "create-parent":
                        return parent
                    if kind == "create-proposal":
                        keys = ("head", "base", "destination")
                        if not isinstance(value, dict) or any(not _text(value.get(key)) for key in keys):
                            raise AuthorityError("canonical proposal identity is required")
                        return tuple(value[key] for key in keys)
                    body = value.get("body") if isinstance(value, dict) else None
                    marker = re.search(r"(?m)^<!-- bong-v10-assignment: ([A-Za-z0-9._-]+) -->\n<!-- bong-operation: [A-Za-z0-9._-]+ -->\n?\Z", body) if isinstance(body, str) else None
                    if marker is None:
                        raise AuthorityError("canonical assignment marker is required")
                    return marker.group(1)

                target = identity(payload)
                previous = db.execute("SELECT payload,state,outcome FROM operations WHERE project=? AND parent=? AND kind=?",
                                      (project_id, parent, kind)).fetchall()
                for prior in previous:
                    if kind == "create-proposal" and prior["state"] == "pending":
                        raise AuthorityError("another proposal create is pending reconciliation")
                    if prior["state"] == "completed" and prior["outcome"] == "confirmed_absent":
                        continue
                    if identity(json.loads(prior["payload"])) == target:
                        raise AuthorityError("create identity already has a protected operation")
            fingerprint = effect_fingerprint(project_id, parent, operation_id, kind, payload)
            self._grant(db, project_id, parent, grant_id, "effect", fingerprint)
            db.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?,?)", (project_id, parent, operation_id, kind,
                       encoded, payload_hash, owner_generation, "pending", None, None))
            return {"state": "new", "operation_id": operation_id}

    def mark_launch_progress(self, project_id, parent, operation_id, owner_generation, request_digest, stage, *, handle=None):
        """Atomically fence irreversible launch submission and observer claims."""
        self._project(project_id)
        _require_texts(parent, operation_id, request_digest)
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            row = db.execute("SELECT kind,payload,generation,state,proof FROM operations WHERE project=? AND parent=? AND operation_id=?",
                             (project_id, parent, operation_id)).fetchone()
            if (row is None or row["kind"] != "launch" or row["state"] != "pending"
                    or row["generation"] != owner_generation
                    or json.loads(row["payload"]).get("host_request_digest") != request_digest):
                return False
            previous = json.loads(row["proof"]) if row["proof"] is not None else None
            allowed = ((previous is None and stage == "accepted" and _text(handle))
                       or (previous is None and stage == "issued" and handle is None)
                       or (previous == {"stage": "issued", "handle": None} and stage == "claiming" and handle is None))
            if not allowed:
                return False
            db.execute("UPDATE operations SET proof=? WHERE project=? AND parent=? AND operation_id=?",
                       (_json({"stage": stage, "handle": handle}), project_id, parent, operation_id))
            return True

    def require_effect(self, project_id, parent, operation_id, kind, payload, owner_generation, *, grant_id,
                       decision_snapshot=None, work_grant_id=None):
        """Recheck a pending effect and its exact current grant at the point of use.

        This does not make a pending operation safe to repeat. A caller may submit
        only on the initial ``new`` receipt; replay must reconcile the readback.
        """
        self._project(project_id)
        _require_texts(parent, operation_id, kind)
        encoded, payload_hash = _json(payload), _fingerprint(payload)
        with self._transaction(owner_generation, readonly=True) as db:
            parent = self._parent(db, project_id, parent)
            row = db.execute(
                "SELECT kind,payload,fingerprint,generation,state FROM operations "
                "WHERE project=? AND parent=? AND operation_id=?",
                (project_id, parent, operation_id),
            ).fetchone()
            if (row is None or row["kind"] != kind or row["payload"] != encoded
                    or row["fingerprint"] != payload_hash or row["generation"] != owner_generation
                    or row["state"] != "pending"):
                raise AuthorityError("current matching pending effect is required")
            self._grant(db, project_id, parent, grant_id, "effect",
                        effect_fingerprint(project_id, parent, operation_id, kind, payload))
            if kind == "launch":
                self._recheck_launch(db, project_id, parent, payload, owner_generation, decision_snapshot, work_grant_id)
            return {"state": "pending", "operation_id": operation_id}

    def require_no_pending_effects(self, project_id, owner_generation, *, except_operation=None):
        """Hold delivery while any other potentially executed effect is unresolved."""
        self._project(project_id)
        with self._transaction(owner_generation, readonly=True) as db:
            rows = db.execute("SELECT parent,operation_id FROM operations WHERE project=? AND state='pending'",
                              (project_id,)).fetchall()
            if any((row["parent"], row["operation_id"]) != except_operation for row in rows):
                raise AuthorityError("another effect is pending reconciliation")
            return {"state": "clear"}

    def load_operation(self, project_id, parent, operation_id, owner_generation=None):
        """Read one protected operation and its recorded outcome."""
        self._project(project_id)
        _require_texts(parent, operation_id)
        if owner_generation is None:
            owner_generation = self.owner_generation()
        with self._transaction(owner_generation, allow_paused=True, readonly=True) as db:
            parent = self._parent(db, project_id, parent)
            row = db.execute("SELECT kind,payload,generation,state,outcome,proof FROM operations "
                             "WHERE project=? AND parent=? AND operation_id=?",
                             (project_id, parent, operation_id)).fetchone()
            if row is None:
                return None
            return {"kind": row["kind"], "payload": json.loads(row["payload"]), "generation": row["generation"],
                    "state": row["state"], "outcome": row["outcome"],
                    "proof": json.loads(row["proof"]) if row["proof"] is not None else None}

    def _recheck_launch(self, db, project_id, parent, payload, generation, snapshot, work_grant_id):
        if not isinstance(payload, dict) or not isinstance(snapshot, dict):
            raise AuthorityError("fresh launch facts are required")
        digest = payload.get("host_request_digest")
        if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or snapshot.get("host_request_digest") != digest):
            raise AuthorityError("fresh exact host request binding is required")
        assignment, attempt_key = payload.get("assignment"), payload.get("attempt_key")
        row = db.execute("SELECT * FROM attempts WHERE project=? AND parent=? AND assignment=? AND attempt_key=?", (project_id, parent, assignment, attempt_key)).fetchone()
        if row is None or row["state"] != "reserved" or row["generation"] != generation:
            raise AuthorityError("current reservation is required")
        self._require_escalation_retry(db, project_id, parent, assignment, row["fingerprint"],
                                       snapshot.get("spec_revision"), attempt_key)
        if row["phase"] != "test" or decide("edit_test", snapshot).decision != "Allow":
            raise AuthorityError("fresh test-phase decision is required")
        request, owner = snapshot.get("request", {}), snapshot.get("owner", {})
        if (request.get("project") != project_id or request.get("checkout") != row["checkout"]
                or request.get("revision") != row["base"] or owner.get("expected") != generation
                or owner.get("supplied") != generation or request.get("actor") != payload.get("actor")):
            raise AuthorityError("fresh launch decision differs from reservation")
        self._require_current_context(db, project_id, parent, assignment, row["fingerprint"], snapshot)
        self._require_launch_approvals(db, project_id, parent, assignment, payload)
        selectors, actions, files = json.loads(row["selectors"]), json.loads(row["actions"]), request.get("files")
        if (not isinstance(files, (list, tuple)) or not files or any(not contained_path(Path(row["checkout"]), name)
                or not any(selector_matches(selector, name) for selector in selectors) for name in files)):
            raise AuthorityError("launch files exceed approved scope")
        work_hash = work_fingerprint(project_id, parent, assignment, attempt_key, row["checkout"], row["base"], row["phase"], actions, selectors, files)
        self._grant(db, project_id, parent, work_grant_id, "work", work_hash)
        context = {"project": project_id, "parent": parent, "assignment": assignment, "attempt": attempt_key, "phase": row["phase"]}
        if not callable(self._settlement_verifier) or self._settlement_verifier(context, "phase_grant", snapshot) is not True:
            raise AuthorityError("fresh host and scoped access are unverified")

    def finish_operation(self, project_id, parent, operation_id, outcome, owner_generation, *, proof):
        self._project(project_id)
        if outcome not in ("completed", "confirmed_absent") or not isinstance(proof, dict):
            raise AuthorityError("settlement outcome and independent proof are required")
        with self._transaction(owner_generation, allow_paused=True) as db:
            parent = self._parent(db, project_id, parent)
            row = db.execute("SELECT * FROM operations WHERE project=? AND parent=? AND operation_id=?", (project_id, parent, operation_id)).fetchone()
            if row is None:
                raise AuthorityError("operation was not prepared")
            if row["state"] == "completed":
                if row["outcome"] != outcome or row["proof"] != _json(proof):
                    raise AuthorityError("settlement conflicts with protected history")
                return {"state": "completed", "operation_id": operation_id}
            if row["kind"] == "launch" and row["proof"] is not None:
                progress = json.loads(row["proof"])
                if isinstance(progress, dict) and progress.get("stage") == "accepted":
                    if outcome != "completed" or proof.get("handle") != progress.get("handle"):
                        raise AuthorityError("settlement must preserve the accepted launch handle")
                if isinstance(progress, dict) and progress.get("stage") == "issued" and outcome == "completed":
                    raise AuthorityError("issued launch must be claimed before positive settlement")
            if not callable(self._settlement_verifier) or self._settlement_verifier(dict(row), outcome, proof) is not True:
                raise AuthorityError("independent settlement is unverified")
            db.execute("UPDATE operations SET state='completed',outcome=?,proof=? WHERE project=? AND parent=? AND operation_id=?", (outcome, _json(proof), project_id, parent, operation_id))
            return {"state": "completed", "operation_id": operation_id}

    def record_event(self, project_id, assignment, attempt_key, event_id, payload, owner_generation, *,
                     decision_snapshot=None, work_grant_id=None, writer_phase=None):
        self._project(project_id)
        _require_texts(assignment, attempt_key, event_id)
        if not isinstance(payload, dict) or type(payload.get("ordinal")) is not int or payload["ordinal"] < 1:
            raise AuthorityError("ordered observer evidence is required")
        if event_id.startswith("escalation:") or str(payload.get("kind", "")).startswith("escalation-"):
            raise AuthorityError("escalation evidence requires its protected transition")
        encoded, fingerprint = _json(payload), _fingerprint(payload)
        if len(encoded) > 262144:
            raise AuthorityError("event exceeds the size limit")
        host_result = payload.get("kind") == "host_result" or event_id.startswith("host-result:")
        if host_result:
            if (payload.get("kind") != "host_result" or event_id != "host-result:" + attempt_key
                    or not isinstance(decision_snapshot, dict) or not _text(work_grant_id)
                    or decision_snapshot.get("event", {}).get("event_id") != event_id
                    or decision_snapshot.get("event", {}).get("payload_fingerprint") != fingerprint):
                raise AuthorityError("host result requires the exact current acceptance decision")
            context = {"project": project_id, "assignment": assignment, "attempt": attempt_key,
                       "phase": writer_phase}
            if not callable(self._settlement_verifier) or self._settlement_verifier(context, "phase_grant", decision_snapshot) is not True:
                raise AuthorityError("current result source and scoped access are unverified")
        with self._transaction(owner_generation) as db:
            attempt = db.execute("SELECT * FROM attempts WHERE project=? AND assignment=? AND attempt_key=?", (project_id, assignment, attempt_key)).fetchone()
            if attempt is None:
                raise AuthorityError("event attempt is unknown")
            if host_result:
                self._require_result_phase(db, project_id, attempt["parent"], assignment, attempt_key,
                                           owner_generation, decision_snapshot, work_grant_id, writer_phase)
                launch = db.execute("SELECT payload FROM operations WHERE project=? AND parent=? AND operation_id=?",
                                    (project_id, attempt["parent"], "launch:" + attempt_key)).fetchone()
                launch_payload = json.loads(launch["payload"]) if launch else {}
                result = payload.get("result")
                if (attempt["state"] != "settled" or payload.get("generation") != owner_generation
                        or payload.get("attempt") != attempt_key or payload.get("recipient") != launch_payload.get("actor")
                        or payload.get("request_digest") != launch_payload.get("host_request_digest")
                        or not isinstance(payload.get("proof"), dict) or not payload["proof"]
                        or not isinstance(result, dict) or result.get("recipient") != payload.get("recipient")
                        or result.get("attempt_key") != attempt_key or result.get("owner_generation") != owner_generation
                        or result.get("handle") != payload.get("handle") or result.get("phase") != writer_phase
                        or result.get("base") != attempt["base"] or result.get("checkout") != attempt["checkout"]):
                    raise AuthorityError("host result differs from the protected launch or settlement")
            row = db.execute("SELECT fingerprint,payload FROM events WHERE project=? AND assignment=? AND attempt_key=? AND event_id=?", (project_id, assignment, attempt_key, event_id)).fetchone()
            if row:
                if row["fingerprint"] != fingerprint or row["payload"] != encoded:
                    raise AuthorityError("event conflict")
                return {"state": "already_recorded", "event_id": event_id}
            previous = db.execute("SELECT payload FROM events WHERE project=? AND assignment=? AND attempt_key=?", (project_id, assignment, attempt_key)).fetchall()
            last = max((json.loads(item[0]).get("ordinal", 0) for item in previous), default=0)
            if payload["ordinal"] != last + 1:
                raise AuthorityError("observation history is reordered")
            context = {"attempt": dict(attempt), "event_id": event_id, "payload_fingerprint": fingerprint}
            if not callable(self._settlement_verifier) or self._settlement_verifier(context, "event_observation", payload) is not True:
                raise AuthorityError("independent observation is unverified")
            db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?)", (project_id, assignment, attempt_key, event_id, encoded, fingerprint, owner_generation))
            return {"state": "recorded", "event_id": event_id}

    def load_event(self, project_id, parent, assignment, attempt_key, event_id):
        """Read protected evidence only for its original parent and attempt."""
        self._project(project_id)
        _require_texts(parent, assignment, attempt_key, event_id)
        with self._connection() as db:
            parent = self._parent(db, project_id, parent)
            row = db.execute(
                "SELECT e.payload,e.generation FROM events e JOIN attempts a "
                "ON a.project=e.project AND a.assignment=e.assignment AND a.attempt_key=e.attempt_key "
                "WHERE a.project=? AND a.parent=? AND a.assignment=? AND a.attempt_key=? AND e.event_id=?",
                (project_id, parent, assignment, attempt_key, event_id),
            ).fetchone()
            return None if row is None else {"payload": json.loads(row["payload"]), "generation": row["generation"]}

    def quarantine_event(self, project_id, assignment, attempt_key, event_id, payload, reported_generation, owner_generation, *, proof):
        """Current owner records a stale callback as an observation, never accepted work."""
        self._project(project_id)
        _require_texts(assignment, attempt_key, event_id)
        if type(reported_generation) is not int or reported_generation == owner_generation:
            raise AuthorityError("a distinct stale generation is required")
        encoded, fingerprint = _json(payload), _fingerprint(payload)
        if len(encoded) > 262144:
            raise AuthorityError("event exceeds the size limit")
        with self._transaction(owner_generation, allow_paused=True) as db:
            context = {"project": project_id, "assignment": assignment, "attempt": attempt_key,
                       "event_id": event_id, "fingerprint": fingerprint, "reported_generation": reported_generation}
            if not callable(self._settlement_verifier) or self._settlement_verifier(context, "quarantine_observation", proof) is not True:
                raise AuthorityError("callback observation is unverified")
            db.execute("INSERT OR IGNORE INTO quarantined_events VALUES (?,?,?,?,?,?,?)", (project_id, assignment, attempt_key, event_id, fingerprint, encoded, str(reported_generation)))
            return {"state": "quarantined", "event_id": event_id}

    def record_policy(self, project_id, parent, policy_revision, rules_status, rules_fingerprint, approval_id, owner_generation):
        self._project(project_id)
        _require_texts(parent, policy_revision, rules_fingerprint, approval_id)
        if rules_status not in ("present", "none_approved"):
            raise AuthorityError("rules must be present or explicitly approved as absent")
        fingerprint = policy_fingerprint(project_id, policy_revision, rules_status, rules_fingerprint)
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            self._approval(db, approval_id, project_id, parent, fingerprint)
            db.execute("INSERT INTO policies VALUES (?,?,?,?,?) ON CONFLICT(project) DO UPDATE SET "
                       "revision=excluded.revision,rules_status=excluded.rules_status,"
                       "rules_fingerprint=excluded.rules_fingerprint,approval_id=excluded.approval_id",
                       (project_id, policy_revision, rules_status, rules_fingerprint, approval_id))
            return {"state": "recorded", "policy_revision": policy_revision}

    def load_policy(self, project_id):
        self._project(project_id)
        with self._connection() as db:
            row = db.execute("SELECT p.*,a.active FROM policies p JOIN approvals a ON a.id=p.approval_id WHERE p.project=?", (project_id,)).fetchone()
            if row is None or not row["active"]:
                return None
            return {"revision": row["revision"], "rules_status": row["rules_status"],
                    "rules_fingerprint": row["rules_fingerprint"], "approval_id": row["approval_id"]}

    def _require_policy(self, db, project_id, policy_revision):
        row = db.execute("SELECT p.revision,a.active FROM policies p JOIN approvals a ON a.id=p.approval_id WHERE p.project=?", (project_id,)).fetchone()
        if row is None or not row["active"] or row["revision"] != policy_revision:
            raise AuthorityError("current protected policy and rules decision are required")

    def _predecessor_binding(self, db, project, parent, predecessor, content, binding, policy, *, integrated):
        """Check a protected child binding without revisiting tracker dependencies."""
        ticket, fingerprint, revision = predecessor["ticket_id"], predecessor["fingerprint"], content["spec_revision"]
        if not isinstance(binding, dict):
            return False
        if set(binding) == {"human_operation"}:
            if content.get("initial_state") not in ("needs-human", "needs-grilling") or not _text(binding["human_operation"]):
                return False
            row = db.execute("SELECT kind,payload,state,outcome,proof FROM operations WHERE project=? AND parent=? AND operation_id=?",
                             (project, parent, binding["human_operation"])).fetchone()
            if row is None or row["kind"] != "human-observation" or row["state"] != "completed" or row["outcome"] != "completed":
                return False
            observation, proof = json.loads(row["payload"]), json.loads(row["proof"] or "null")
            if (not isinstance(observation, dict) or proof != {"kind": "human-observation", "observation": observation}
                    or observation.get("project") != project or observation.get("parent") != parent
                    or observation.get("ticket") != ticket or observation.get("scope_fingerprint") != fingerprint
                    or observation.get("spec_revision") != revision
                    or not all(_text(observation.get(key)) for key in ("owner", "actor", "screen", "revision", "evidence"))
                    or observation["owner"] != observation["actor"]):
                return False
            conditions = [item["id"] for item in content.get("criteria", [])]
            cases = observation.get("cases")
            return (bool(conditions) and len(conditions) == len(set(conditions)) and isinstance(cases, list)
                    and len(cases) == len(conditions) and all(isinstance(case, dict) for case in cases)
                    and {case.get("id") for case in cases} == set(conditions)
                    and all(case.get("status") == "passed" and all(case.get(k) for k in ("expected", "actual", "evidence"))
                            and case.get("expected") == case.get("actual") for case in cases))
        keys = {"attempt", "review_event", "integration_operation"} if integrated else {"attempt", "review_event"}
        if set(binding) != keys or content.get("initial_state") != "ready-for-agent" or not all(_text(v) for v in binding.values()):
            return False
        attempt = db.execute("SELECT state,phase,fingerprint FROM attempts WHERE project=? AND parent=? AND assignment=? AND attempt_key=?",
                             (project, parent, ticket, binding["attempt"])).fetchone()
        event = db.execute("SELECT payload FROM events WHERE project=? AND assignment=? AND attempt_key=? AND event_id=?",
                           (project, ticket, binding["attempt"], binding["review_event"])).fetchone()
        if (attempt is None or attempt["state"] not in ("settled", "released") or attempt["phase"] != "review"
                or attempt["fingerprint"] != fingerprint or event is None):
            return False
        payload = json.loads(event["payload"])
        review = payload.get("record") if isinstance(payload, dict) and payload.get("kind") == "independent-review" else None
        if (not isinstance(review, dict) or review.get("project") != project or review.get("parent") != parent
                or review.get("assignment") != ticket or review.get("attempt") != binding["attempt"]
                or review.get("scope_fingerprint") != fingerprint or review.get("spec_revision") != revision
                or review.get("policy_revision") != policy["revision"] or review.get("rules_fingerprint") != policy["rules_fingerprint"]
                or review.get("verdict") != "pass" or review.get("independent") is not True
                or not _text(review.get("reviewer")) or not _text(review.get("implementer"))
                or review["reviewer"] == review["implementer"] or not _text(review.get("evidence"))
                or not isinstance(review.get("head"), str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", review["head"])):
            return False
        try:
            self._require_delivery_in_db(db, project, parent, ticket, binding["attempt"], review)
        except (AuthorityError, KeyError, TypeError, ValueError):
            return False
        if not integrated:
            return True
        integration = db.execute("SELECT kind,payload,state,outcome,proof FROM operations WHERE project=? AND parent=? AND operation_id=?",
                                 (project, parent, binding["integration_operation"])).fetchone()
        if integration is None or integration["kind"] != "integrate-ticket" or integration["state"] != "completed" or integration["outcome"] != "completed":
            return False
        expected = {"parent": parent, "ticket": ticket, "attempt": binding["attempt"], "head": review["head"],
                    "base": review.get("integration_base"), "review_event": binding["review_event"]}
        proof = json.loads(integration["proof"] or "null")
        merged = proof.get("merged_head") if isinstance(proof, dict) else None
        return (json.loads(integration["payload"]) == expected and isinstance(merged, str)
                and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", merged) is not None
                and proof == {**expected, "merged_head": merged})

    def _predecessor_build_binding(self, db, project, parent, predecessor, content, reference, policy):
        if (not isinstance(reference, dict) or set(reference) != {"ticket", "attempt", "event_id"}
                or not all(_text(value) for value in reference.values())):
            return False
        row = db.execute("SELECT e.payload FROM events e JOIN attempts a ON a.project=e.project "
                         "AND a.assignment=e.assignment AND a.attempt_key=e.attempt_key "
                         "WHERE a.project=? AND a.parent=? AND a.assignment=? AND a.attempt_key=? AND e.event_id=?",
                         (project, parent, reference["ticket"], reference["attempt"], reference["event_id"])).fetchone()
        if row is None:
            return False
        from bong_acceptance import evaluate
        event = json.loads(row["payload"])
        current = event.get("current") if isinstance(event, dict) else None
        record = event.get("record") if isinstance(event, dict) else None
        bindings = event.get("bindings") if isinstance(event, dict) else None
        if (not isinstance(event, dict) or event.get("kind") != "build-acceptance" or event.get("parent") != parent
                or not isinstance(current, dict) or current.get("project") != project or current.get("parent") != parent
                or current.get("spec_revision") != content["spec_revision"] or current.get("policy_revision") != policy["revision"]
                or current.get("rules_fingerprint") != policy["rules_fingerprint"] or not isinstance(record, dict)
                or record.get("independent") is not True or record.get("project") != project or record.get("parent") != parent
                or record.get("spec_revision") != content["spec_revision"] or not isinstance(bindings, list)):
            return False
        manifest = db.execute("SELECT i.local_ref,i.ticket_id,i.fingerprint,i.content,a.active FROM intents i "
                              "JOIN approvals a ON a.id=i.approval_id WHERE i.project=? AND i.parent=?", (project, parent)).fetchall()
        if not manifest or any(not item["active"] or not _text(item["ticket_id"]) for item in manifest):
            return False
        approved_set = {item["local_ref"]: {"fingerprint": item["fingerprint"], "content": json.loads(item["content"])}
                        for item in manifest}
        conditions = sorted(case["id"] for item in approved_set.values() for case in item["content"].get("criteria", []))
        if (current.get("scope_fingerprint") != _fingerprint(approved_set) or not conditions
                or len(conditions) != len(set(conditions)) or event.get("conditions") != conditions
                or len(bindings) != len(manifest) or any(not isinstance(item, dict) for item in bindings)
                or {item.get("ticket") for item in bindings} != {item["ticket_id"] for item in manifest}
                or not evaluate(record, current, conditions)["eligible"]):
            return False
        implementation = [item for item in bindings if isinstance(item, dict) and "attempt" in item]
        if (not implementation or implementation[0].get("ticket") != reference["ticket"]
                or implementation[0].get("attempt") != reference["attempt"]):
            return False
        matches = [item for item in bindings if isinstance(item, dict) and item.get("ticket") == predecessor["ticket_id"]]
        if len(matches) != 1:
            return False
        binding = {key: value for key, value in matches[0].items() if key != "ticket"}
        if not self._predecessor_binding(db, project, parent, predecessor, content, binding, policy, integrated=False):
            return False
        cases = {case.get("id"): case for case in record.get("cases", []) if isinstance(case, dict)}
        if "human_operation" in binding:
            human = db.execute("SELECT payload FROM operations WHERE project=? AND parent=? AND operation_id=?",
                               (project, parent, binding["human_operation"])).fetchone()
            observation = json.loads(human["payload"])
            return all(all(cases.get(case["id"], {}).get(key) == case.get(key)
                           for key in ("status", "expected", "actual", "evidence")) for case in observation["cases"])
        review_row = db.execute("SELECT payload FROM events WHERE project=? AND assignment=? AND attempt_key=? AND event_id=?",
                                (project, predecessor["ticket_id"], binding["attempt"], binding["review_event"])).fetchone()
        review = json.loads(review_row["payload"])["record"]
        return (review["head"] in current["component_heads"] and any(
            isinstance(component, dict) and component.get("head") == review["head"]
            and component.get("reviewer") == review["reviewer"] and component.get("evidence") == review["evidence"]
            for component in record.get("component_reviews", [])))

    def _require_managed_predecessor(self, db, project, parent, fact, spec_revision, policy):
        """Require current tracker facts and a matching completed protected close."""
        if (not isinstance(fact, dict) or set(fact) != {"ticket", "local_ref", "revision", "state", "labels", "approved_fingerprint", "spec_revision"}
                or type(fact.get("ticket")) is not int or fact["ticket"] < 1 or not _text(fact.get("local_ref"))
                or not _text(fact.get("revision")) or fact.get("state") != "closed" or not isinstance(fact.get("labels"), list)
                or any(not _text(label) for label in fact["labels"]) or fact["labels"] != sorted(set(fact["labels"]))
                or set(fact["labels"]) & {"spec", "blocked", "needs-human", "needs-grilling", "needs-triage"}
                or len(set(fact["labels"]) & {"ready-for-agent", "in-progress", "in-review"}) > 1):
            raise AuthorityError("managed predecessor revision, state or holds are unverified")
        predecessor = db.execute("SELECT i.local_ref,i.ticket_id,i.fingerprint,i.content,a.active FROM intents i "
                                 "JOIN approvals a ON a.id=i.approval_id WHERE i.project=? AND i.parent=? AND i.ticket_id=?",
                                 (project, parent, str(fact["ticket"]))).fetchone()
        if (predecessor is None or not predecessor["active"] or predecessor["local_ref"] != fact["local_ref"]
                or predecessor["fingerprint"] != fact["approved_fingerprint"]):
            raise AuthorityError("managed predecessor approval is missing or changed")
        content = json.loads(predecessor["content"])
        if (not _text(content.get("spec_revision")) or content["spec_revision"] != spec_revision
                or fact["spec_revision"] != content["spec_revision"]):
            raise AuthorityError("managed predecessor specification is stale")
        operations = db.execute("SELECT operation_id,payload,state,outcome,proof FROM operations "
                                "WHERE project=? AND parent=? AND kind='close-issue'", (project, parent)).fetchall()
        matches = []
        for operation in operations:
            payload = json.loads(operation["payload"])
            if not isinstance(payload, dict) or type(payload.get("ticket")) is not int:
                if operation["state"] != "completed":
                    raise AuthorityError("ambiguous pending close requires reconciliation")
                continue
            if payload["ticket"] != fact["ticket"]:
                continue
            if operation["state"] != "completed":
                raise AuthorityError("managed predecessor close remains pending")
            proof = json.loads(operation["proof"] or "null")
            remote = proof.get("object") if isinstance(proof, dict) else None
            if (operation["outcome"] != "completed" or not _text(payload.get("expected_revision"))
                    or not isinstance(remote, dict) or proof.get("complete") is not True
                    or proof.get("kind") != "close-issue" or proof.get("operation_id") != operation["operation_id"]
                    or str(remote.get("number", remote.get("iid"))) != str(fact["ticket"])
                    or str(remote.get("state", "")).lower() != "closed" or remote.get("revision") != fact["revision"]):
                continue
            component = payload.get("component")
            if (self._predecessor_binding(db, project, parent, predecessor, content, component, policy, integrated=True)
                    or self._predecessor_build_binding(db, project, parent, predecessor, content, payload.get("acceptance"), policy)):
                matches.append(operation["operation_id"])
        if not matches:
            raise AuthorityError("managed predecessor has no current revision-bound protected close")
        return {"state": "verified", "ticket": fact["ticket"], "close_operations": sorted(matches)}

    def require_managed_predecessor(self, project_id, parent, fact, spec_revision):
        """Recheck one captured predecessor against protected rows during refresh."""
        self._project(project_id)
        generation = self.owner_generation()
        with self._transaction(generation, readonly=True) as db:
            parent = self._parent(db, project_id, parent)
            policy = db.execute("SELECT p.revision,p.rules_fingerprint,a.active FROM policies p "
                                "JOIN approvals a ON a.id=p.approval_id WHERE p.project=?", (project_id,)).fetchone()
            if policy is None or not policy["active"]:
                raise AuthorityError("current protected policy is required")
            return self._require_managed_predecessor(db, project_id, parent, fact, spec_revision, policy)

    def _require_current_context(self, db, project_id, parent, assignment, fingerprint, snapshot, *, accepting=False, allow_closed=False):
        """Match captured tracker and condition facts to the protected current intent."""
        rows = db.execute("SELECT i.fingerprint,i.content,i.ticket_id,a.active FROM intents i "
                          "JOIN approvals a ON a.id=i.approval_id WHERE i.project=? AND i.parent=? "
                          "AND (i.ticket_id=? OR i.local_ref=?)", (project_id, parent, assignment, assignment)).fetchall()
        if len(rows) != 1 or not rows[0]["active"] or rows[0]["fingerprint"] != fingerprint:
            raise AuthorityError("approved intent is no longer current")
        content = json.loads(rows[0]["content"])
        if not accepting and content.get("initial_state") != "ready-for-agent":
            raise AuthorityError("human-only or unapproved work cannot reserve or launch a worker")
        condition = [item for item in content.get("criteria", []) if item.get("id") == snapshot.get("condition_id")]
        if (not _text(content.get("spec_revision")) or snapshot.get("spec_revision") != content["spec_revision"]
                or len(condition) != 1 or snapshot.get("condition") !=
                {"approved": _fingerprint(condition[0]), "current": _fingerprint(condition[0])}):
            raise AuthorityError("current approved specification and condition are required")
        request = snapshot.get("request", {})
        policy = db.execute("SELECT p.revision,p.rules_fingerprint,a.active FROM policies p "
                            "JOIN approvals a ON a.id=p.approval_id WHERE p.project=?", (project_id,)).fetchone()
        if (policy is None or not policy["active"] or policy["revision"] != request.get("policy_revision")
                or policy["rules_fingerprint"] != snapshot.get("rules_fingerprint")):
            raise AuthorityError("current protected policy and rules decision are required")
        observation = snapshot.get("tracker_observation")
        required = {"source": "tracker_adapter", "project": project_id, "parent": parent,
                    "assignment": rows[0]["ticket_id"], "spec_revision": content["spec_revision"],
                    "approved_fingerprint": fingerprint, "parent_state": "open", "parent_holds": False}
        allowed_states = {"ready-for-agent", "in-progress", "in-review"} if accepting else {"ready-for-agent"}
        if (not _text(rows[0]["ticket_id"]) or not isinstance(observation, dict)
                or any(observation.get(key) != value for key, value in required.items())
                or (observation.get("state") not in allowed_states and not
                    (accepting and allow_closed and observation.get("issue_state") == "closed"
                     and observation.get("state") == "none"))
                or observation.get("issue_state") not in ({"open", "closed"} if accepting and allow_closed else {"open"})):
            raise AuthorityError("fresh tracker identity, parent and hold evidence are required")
        for key in ("blockers", "parent_blockers"):
            values = observation.get(key)
            if (not isinstance(values, list) or any(type(value) is not int or value < 1 for value in values)
                    or values != sorted(set(values))):
                raise AuthorityError("complete blocker observations are required")
        refs = content.get("dependencies", [])
        if (not isinstance(refs, list) or any(not _text(ref) for ref in refs)
                or len(refs) != len(set(refs)) or observation.get("dependency_refs") != sorted(refs)):
            raise AuthorityError("tracker dependency proof differs from the approved intent")
        numbers = []
        for ref in refs:
            if re.fullmatch(r"#[1-9][0-9]*", ref):
                numbers.append(int(ref[1:]))
            else:
                row = db.execute("SELECT ticket_id FROM intents WHERE project=? AND parent=? AND local_ref=?",
                                 (project_id, parent, ref)).fetchone()
                if row is None or not _text(row["ticket_id"]) or not row["ticket_id"].isdigit():
                    raise AuthorityError("approved dependency has no tracker binding")
                numbers.append(int(row["ticket_id"]))
        if sorted(numbers) != observation["blockers"]:
            raise AuthorityError("tracker blocker identifiers differ from the approved dependencies")
        managed = []
        for number in sorted(set(observation["blockers"] + observation["parent_blockers"])):
            if db.execute("SELECT 1 FROM intents WHERE project=? AND parent=? AND ticket_id=?",
                          (project_id, parent, str(number))).fetchone():
                managed.append(number)
        facts = observation.get("managed_predecessors", [])
        if (not isinstance(facts, list) or any(not isinstance(fact, dict) for fact in facts)
                or [fact.get("ticket") for fact in facts] != managed):
            raise AuthorityError("complete managed predecessor observations are required")
        for fact in facts:
            self._require_managed_predecessor(db, project_id, parent, fact, content["spec_revision"], policy)
        return content

    def _launch_approvals(self, db, project, parent, assignment):
        intents = db.execute("SELECT i.approval_id FROM intents i JOIN approvals a ON a.id=i.approval_id "
                             "WHERE i.project=? AND i.parent=? AND (i.ticket_id=? OR i.local_ref=?) AND a.active=1",
                             (project, parent, assignment, assignment)).fetchall()
        policy = db.execute("SELECT p.approval_id FROM policies p JOIN approvals a ON a.id=p.approval_id "
                            "WHERE p.project=? AND a.active=1", (project,)).fetchone()
        if len(intents) != 1 or policy is None:
            raise AuthorityError("current intent and policy approvals are required")
        return {"intent_approval_id": intents[0]["approval_id"], "policy_approval_id": policy["approval_id"]}

    def _require_launch_approvals(self, db, project, parent, assignment, payload):
        approvals = self._launch_approvals(db, project, parent, assignment)
        if any(payload.get(key) != value for key, value in approvals.items()):
            raise AuthorityError("approval changed since the protected reservation")

    def _escalation_scope(self, db, project, parent, assignment, fingerprint, revision):
        rows = db.execute(
            "SELECT i.local_ref,i.ticket_id,i.fingerprint,i.content,a.active FROM intents i "
            "JOIN approvals a ON a.id=i.approval_id WHERE i.project=? AND i.parent=? "
            "AND (i.local_ref=? OR i.ticket_id=?)", (project, parent, assignment, assignment),
        ).fetchall()
        if len(rows) != 1 or not rows[0]["active"] or rows[0]["fingerprint"] != fingerprint:
            raise AuthorityError("current approved escalation scope is required")
        content = json.loads(rows[0]["content"])
        if not _text(revision) or content.get("spec_revision") != revision:
            raise AuthorityError("escalation revision differs from the approved intent")
        return (rows[0]["local_ref"], rows[0]["ticket_id"] or rows[0]["local_ref"])

    def _append_escalation_event(self, db, project, assignment, attempt, event_id, payload, generation):
        encoded, digest = _json(payload), _fingerprint(payload)
        if len(encoded) > 262144:
            raise AuthorityError("escalation evidence exceeds the size limit")
        existing = db.execute(
            "SELECT payload,fingerprint FROM events WHERE project=? AND assignment=? AND attempt_key=? AND event_id=?",
            (project, assignment, attempt, event_id),
        ).fetchone()
        if existing:
            if existing["payload"] != encoded or existing["fingerprint"] != digest:
                raise AuthorityError("escalation event conflicts with protected history")
            return "already_recorded"
        db.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?)",
                   (project, assignment, attempt, event_id, encoded, digest, generation))
        return "recorded"

    def _escalation_history(self, db, project, parent, assignment, fingerprint, revision, *, candidate=None):
        aliases = self._escalation_scope(db, project, parent, assignment, fingerprint, revision)
        attempts = db.execute(
            "SELECT * FROM attempts WHERE project=? AND parent=? AND assignment IN (?,?) AND fingerprint=?",
            (project, parent, *aliases, fingerprint),
        ).fetchall()
        rows = db.execute(
            "SELECT e.rowid AS sequence,e.attempt_key,e.event_id,e.payload FROM events e JOIN attempts a "
            "ON a.project=e.project AND a.assignment=e.assignment AND a.attempt_key=e.attempt_key "
            "WHERE a.project=? AND a.parent=? AND a.assignment IN (?,?) AND a.fingerprint=? ORDER BY e.rowid",
            (project, parent, *aliases, fingerprint),
        ).fetchall()
        events = [{"sequence": row["sequence"], "attempt": row["attempt_key"],
                   "event_id": row["event_id"], "payload": json.loads(row["payload"])} for row in rows]
        markers = {event["attempt"]: event for event in events if event["event_id"] == "escalation:reservation"}
        outcomes = {event["attempt"]: event for event in events if event["event_id"] == "escalation:outcome"}
        infrastructure = {event["attempt"]: event for event in events
                          if event["event_id"] == "escalation:infrastructure"}

        # An independently accepted build followed by the protected integrated release
        # already establishes success, even if no separate outcome was projected.
        integrated = {}
        released = {row["attempt_key"]: row for row in attempts if row["state"] == "released"}
        for op in db.execute("SELECT payload,proof FROM operations WHERE project=? AND parent=? "
                             "AND kind='release-claim' AND state='completed' AND outcome='completed'",
                             (project, parent)):
            value = json.loads(op["payload"])
            if (value.get("parent") == parent and value.get("ticket") in aliases
                    and value.get("disposition") == "integrated" and value.get("attempt") in released):
                integrated[value["attempt"]] = {"payload": value, "proof": json.loads(op["proof"])}
        successes = []
        for row in db.execute(
            "SELECT e.rowid AS sequence,e.payload FROM events e JOIN attempts a "
            "ON a.project=e.project AND a.assignment=e.assignment AND a.attempt_key=e.attempt_key "
            "WHERE a.project=? AND a.parent=?", (project, parent),
        ):
            value = json.loads(row["payload"])
            record = value.get("record") if isinstance(value, dict) else None
            current = value.get("current") if isinstance(value, dict) else None
            if (value.get("kind") != "build-acceptance" or value.get("parent") != parent
                    or not isinstance(current, dict) or current.get("parent") != parent
                    or current.get("project") != project or current.get("spec_revision") != revision
                    or not isinstance(record, dict)
                    or record.get("project") != project or record.get("parent") != parent
                    or record.get("spec_revision") != revision or record.get("independent") is not True):
                continue
            for binding in value.get("bindings", []):
                if (isinstance(binding, dict) and binding.get("ticket") in aliases
                        and binding.get("attempt") in integrated):
                    key = binding["attempt"]
                    context = {"attempt": dict(released[key]), "outcome": "succeeded",
                               "scope": {"project": project, "parent": parent, "assignment": aliases[0],
                                         "scope_fingerprint": fingerprint, "revision": revision}}
                    proof = {"build_acceptance": value, "release": integrated[key]}
                    if (callable(self._settlement_verifier)
                            and self._settlement_verifier(context, "delivery_outcome", proof) is True):
                        successes.append((row["sequence"], key))
        successful_attempts = {attempt for _, attempt in successes}
        absent_attempts = set()
        for attempt in attempts:
            key = attempt["attempt_key"]
            if key == candidate:
                continue
            if attempt["state"] not in ("settled", "released"):
                raise AuthorityError("an earlier attempt remains unsettled")
            launch = db.execute(
                "SELECT state,outcome FROM operations WHERE project=? AND parent=? AND operation_id=?",
                (project, parent, "launch:" + key),
            ).fetchone()
            if launch is None or launch["state"] != "completed":
                raise AuthorityError("an earlier launch requires reconciliation")
            if launch["outcome"] == "confirmed_absent":
                absent_attempts.add(key)
                continue
            if launch["outcome"] != "completed":
                raise AuthorityError("an earlier launch outcome is unresolved")
            outcome = outcomes.get(key)
            if outcome is None and key not in infrastructure and key not in successful_attempts:
                raise AuthorityError("a settled delivery requires independently verified terminal outcome")
            if outcome is not None and key in successful_attempts and outcome["payload"].get("outcome") != "succeeded":
                raise AuthorityError("terminal outcome conflicts with accepted delivery")
        successes += [(event["sequence"], event["attempt"]) for event in outcomes.values()
                      if event["payload"].get("outcome") == "succeeded"]
        # A terminal callback can arrive after outcomes for newer attempts. Order
        # delivery cycles by reservation, not by callback arrival.
        last_success = max((markers[key]["sequence"] for _, key in successes if key in markers), default=0)
        failures = [event["attempt"] for event in events
                    if event["attempt"] in markers and markers[event["attempt"]]["sequence"] > last_success
                    and event["event_id"] == "escalation:outcome"
                    and event["payload"].get("outcome") == "failed"]
        requests = {event["payload"].get("request_id"): event for event in events
                    if event["sequence"] > last_success and event["payload"].get("kind") == "escalation-advisor-request"}
        replies = [event for event in events if event["sequence"] > last_success
                   and event["payload"].get("kind") == "escalation-advisor-reply"
                   and event["payload"].get("request_id") in requests]
        reply = replies[-1] if replies else None
        if reply and any(event["event_id"] == "escalation:outcome" and event["payload"].get("outcome") == "failed"
                         and event["sequence"] > reply["sequence"] and event["attempt"] in markers
                         and last_success < markers[event["attempt"]]["sequence"] < reply["sequence"]
                         for event in events):
            reply = None
        post = ([event["attempt"] for event in markers.values()
                 if event["sequence"] > reply["sequence"] and event["attempt"] not in absent_attempts]
                if reply else [])
        resolutions = [event for event in events if reply and event["sequence"] > reply["sequence"]
                       and event["payload"].get("kind") == "escalation-resolution"]
        return {"aliases": aliases, "attempts": attempts, "events": events, "failures": failures,
                "requests": requests, "reply": reply, "post_attempts": post, "resolutions": resolutions}

    def _require_escalation_retry(self, db, project, parent, assignment, fingerprint, revision, attempt):
        state = self._escalation_history(db, project, parent, assignment, fingerprint, revision, candidate=attempt)
        if len(state["failures"]) < 4:
            return
        if state["reply"] is None:
            raise AuthorityError("four delivery failures require a fresh matching advisor reply")
        resolutions = state["resolutions"]
        if any(event["payload"]["proposal"]["action"] in ("release", "abandon") for event in resolutions):
            raise AuthorityError("escalation was released or abandoned; unresolved work remains visible")
        post = state["post_attempts"]
        position = post.index(attempt) if attempt in post else len(post)
        if position < 2:
            return
        retry = [event["payload"] for event in resolutions
                 if event["payload"]["proposal"]["action"] == "retry"]
        if position != 2 or len(retry) != 1 or retry[0]["proposal"]["retry_attempt"] != attempt:
            raise AuthorityError("two post-advice attempts require a bounded human resolution")
        self._approval(db, retry[0]["approval_id"], project, parent, _fingerprint(retry[0]["proposal"]))

    def record_delivery_outcome(self, project_id, parent, assignment, attempt_key, owner_generation, *,
                                outcome, proof):
        """Record one independently verified terminal delivery outcome, never an intermediate observation."""
        self._project(project_id)
        _require_texts(parent, assignment, attempt_key)
        if outcome not in ("failed", "succeeded", "infrastructure") or not isinstance(proof, dict) or not proof:
            raise AuthorityError("terminal outcome and independent evidence are required")
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            attempt = db.execute("SELECT * FROM attempts WHERE project=? AND parent=? AND attempt_key=?",
                                 (project_id, parent, attempt_key)).fetchone()
            if attempt is None:
                raise AuthorityError("attempt is unknown")
            marker = db.execute("SELECT payload FROM events WHERE project=? AND assignment=? AND attempt_key=? "
                                "AND event_id='escalation:reservation'",
                                (project_id, attempt["assignment"], attempt_key)).fetchone()
            if marker is None:
                raise AuthorityError("attempt lacks protected escalation scope")
            scope = json.loads(marker["payload"])
            aliases = self._escalation_scope(db, project_id, parent, assignment, attempt["fingerprint"],
                                             scope.get("revision"))
            if attempt["assignment"] not in aliases:
                raise AuthorityError("outcome belongs to another assignment")
            launch = db.execute("SELECT state,outcome FROM operations WHERE project=? AND parent=? AND operation_id=?",
                                (project_id, parent, "launch:" + attempt_key)).fetchone()
            if (attempt["state"] not in ("settled", "released") or launch is None
                    or launch["state"] != "completed" or launch["outcome"] != "completed"):
                raise AuthorityError("a proven launched and settled attempt is required")
            payload = {"kind": "escalation-outcome", "project": project_id, "parent": parent,
                       "assignment": attempt["assignment"], "attempt": attempt_key,
                       "scope_fingerprint": attempt["fingerprint"], "revision": scope["revision"],
                       "outcome": outcome, "proof": proof}
            context = {"attempt": dict(attempt), "outcome": outcome, "scope": scope}
            if not callable(self._settlement_verifier) or self._settlement_verifier(context, "delivery_outcome", proof) is not True:
                raise AuthorityError("terminal delivery outcome is not independently verified")
            status = self._append_escalation_event(db, project_id, attempt["assignment"], attempt_key,
                "escalation:infrastructure" if outcome == "infrastructure" else "escalation:outcome",
                payload, owner_generation)
            return {"state": status, "attempt_key": attempt_key, "outcome": outcome}

    def escalation_status(self, project_id, parent, assignment, fingerprint, revision, owner_generation):
        self._project(project_id)
        with self._transaction(owner_generation, readonly=True) as db:
            parent = self._parent(db, project_id, parent)
            state = self._escalation_history(db, project_id, parent, assignment, fingerprint, revision)
            last = state["resolutions"][-1]["payload"]["proposal"]["action"] if state["resolutions"] else None
            return {"failed_attempts": state["failures"], "advisor_answered": state["reply"] is not None,
                    "post_advice_attempts": state["post_attempts"], "resolution": last,
                    "unresolved": bool(state["failures"])}

    def prepare_escalation_advice(self, project_id, parent, assignment, fingerprint, revision, owner_generation, *,
                                  request_id, advisor, question, proof):
        self._project(project_id)
        _require_texts(parent, assignment, fingerprint, revision, request_id, advisor, question)
        if not isinstance(proof, dict) or not proof:
            raise AuthorityError("independent advisor request evidence is required")
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            aliases = self._escalation_scope(db, project_id, parent, assignment, fingerprint, revision)
            prior = db.execute("SELECT e.payload FROM events e JOIN attempts a ON a.project=e.project "
                               "AND a.assignment=e.assignment AND a.attempt_key=e.attempt_key "
                               "WHERE a.project=? AND a.parent=? AND a.assignment IN (?,?) AND e.event_id=?",
                               (project_id, parent, *aliases, "escalation:request:" + request_id)).fetchone()
            if prior is not None:
                previous = json.loads(prior["payload"])
                if any(previous.get(key) != value for key, value in {
                    "project": project_id, "parent": parent, "assignment": aliases[0],
                    "scope_fingerprint": fingerprint, "revision": revision, "request_id": request_id,
                    "advisor": advisor, "question": question, "proof": proof}.items()):
                    raise AuthorityError("advisor request identifier conflicts with protected history")
                return {"state": "already_recorded", "request_id": request_id}
            state = self._escalation_history(db, project_id, parent, assignment, fingerprint, revision)
            if len(state["failures"]) < 4 or state["reply"] is not None:
                raise AuthorityError("a current fourth-failure escalation is required")
            anchor = state["failures"][-1]
            attempt = next(row for row in state["attempts"] if row["attempt_key"] == anchor)
            payload = {"kind": "escalation-advisor-request", "project": project_id, "parent": parent,
                       "assignment": state["aliases"][0], "scope_fingerprint": fingerprint, "revision": revision,
                       "request_id": request_id, "advisor": advisor, "question": question,
                       "failed_attempts": state["failures"], "proof": proof}
            event_id = "escalation:request:" + request_id
            prior = db.execute("SELECT assignment,attempt_key,payload FROM events WHERE project=? AND event_id=?",
                               (project_id, event_id)).fetchall()
            if prior and (len(prior) != 1 or prior[0]["assignment"] != attempt["assignment"]
                          or prior[0]["attempt_key"] != anchor or prior[0]["payload"] != _json(payload)):
                raise AuthorityError("advisor request identifier conflicts with protected history")
            for request in state["requests"].values():
                if (request["payload"]["failed_attempts"] == state["failures"]
                        and request["payload"]["request_id"] != request_id):
                    raise AuthorityError("an advisor request for these failures is already pending")
            context = {key: value for key, value in payload.items() if key != "proof"}
            if not callable(self._settlement_verifier) or self._settlement_verifier(context, "advisor_request", proof) is not True:
                raise AuthorityError("selected advisor and current request are unverified")
            status = self._append_escalation_event(db, project_id, attempt["assignment"], anchor,
                                                   event_id, payload, owner_generation)
            return {"state": status, "request_id": request_id}

    def record_escalation_advice(self, project_id, parent, assignment, fingerprint, revision, owner_generation, *,
                                 request_id, advisor, answer, decision, proof):
        self._project(project_id)
        _require_texts(parent, assignment, fingerprint, revision, request_id, advisor, answer, decision)
        if not isinstance(proof, dict) or not proof:
            raise AuthorityError("independent advisor reply evidence is required")
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            aliases = self._escalation_scope(db, project_id, parent, assignment, fingerprint, revision)
            prior = db.execute("SELECT e.payload FROM events e JOIN attempts a ON a.project=e.project "
                               "AND a.assignment=e.assignment AND a.attempt_key=e.attempt_key "
                               "WHERE a.project=? AND a.parent=? AND a.assignment IN (?,?) AND e.event_id=?",
                               (project_id, parent, *aliases, "escalation:reply:" + request_id)).fetchone()
            if prior is not None:
                previous = json.loads(prior["payload"])
                if any(previous.get(key) != value for key, value in {
                    "project": project_id, "parent": parent, "assignment": aliases[0],
                    "scope_fingerprint": fingerprint, "revision": revision, "request_id": request_id,
                    "advisor": advisor, "answer": answer, "decision": decision, "proof": proof}.items()):
                    raise AuthorityError("advisor reply conflicts with protected history")
                return {"state": "already_recorded", "request_id": request_id}
            state = self._escalation_history(db, project_id, parent, assignment, fingerprint, revision)
            request = state["requests"].get(request_id)
            if (request is None or request["payload"]["advisor"] != advisor
                    or request["payload"]["failed_attempts"] != state["failures"]):
                raise AuthorityError("advisor reply is stale or differs from the pending request")
            if state["reply"] is not None and state["reply"]["payload"]["request_id"] != request_id:
                raise AuthorityError("a different advisor reply already resolved this escalation")
            attempt = next(row for row in state["attempts"] if row["attempt_key"] == request["attempt"])
            payload = {"kind": "escalation-advisor-reply", "project": project_id, "parent": parent,
                       "assignment": state["aliases"][0], "scope_fingerprint": fingerprint, "revision": revision,
                       "request_id": request_id, "advisor": advisor, "answer": answer, "decision": decision,
                       "proof": proof}
            context = {"request": request["payload"], "reply": {key: value for key, value in payload.items() if key != "proof"}}
            if not callable(self._settlement_verifier) or self._settlement_verifier(context, "advisor_reply", proof) is not True:
                raise AuthorityError("advisor reply is not independently verified")
            status = self._append_escalation_event(db, project_id, attempt["assignment"], request["attempt"],
                                                   "escalation:reply:" + request_id, payload, owner_generation)
            return {"state": status, "request_id": request_id}

    def _escalation_proposal(self, db, project, parent, assignment, fingerprint, revision, action, retry_attempt):
        state = self._escalation_history(db, project, parent, assignment, fingerprint, revision)
        if (len(state["failures"]) < 4 or state["reply"] is None or len(state["post_attempts"]) < 2
                or action not in ("retry", "release", "abandon")):
            raise AuthorityError("a post-advice human resolution is not currently due")
        if any(item["payload"]["proposal"]["action"] in ("release", "abandon") for item in state["resolutions"]):
            raise AuthorityError("escalation already has a final resolution")
        if action == "retry":
            if not _text(retry_attempt) or any(item["payload"]["proposal"]["action"] == "retry"
                                               for item in state["resolutions"]):
                raise AuthorityError("only one identified bounded retry may be approved")
            if db.execute("SELECT 1 FROM attempts WHERE project=? AND attempt_key=?", (project, retry_attempt)).fetchone():
                raise AuthorityError("human retry attempt key was already used")
        elif retry_attempt is not None:
            raise AuthorityError("release and abandonment cannot authorize a retry")
        reply = state["reply"]
        return {"project": project, "parent": parent, "assignment": state["aliases"][0],
                "scope_fingerprint": fingerprint, "revision": revision,
                "request_id": reply["payload"]["request_id"], "anchor_attempt": reply["attempt"],
                "failed_attempts": state["failures"], "post_advice_attempts": state["post_attempts"],
                "action": action, "retry_attempt": retry_attempt}

    def prepare_escalation_resolution(self, project_id, parent, assignment, fingerprint, revision, owner_generation, *,
                                      action, retry_attempt=None):
        self._project(project_id)
        with self._transaction(owner_generation, readonly=True) as db:
            parent = self._parent(db, project_id, parent)
            proposal = self._escalation_proposal(db, project_id, parent, assignment, fingerprint, revision,
                                                 action, retry_attempt)
            return {"proposal": proposal, "approval_fingerprint": _fingerprint(proposal)}

    def resolve_escalation(self, project_id, parent, assignment, fingerprint, revision, owner_generation, *,
                           proposal, approval_id, proof):
        self._project(project_id)
        _require_texts(approval_id)
        if not isinstance(proposal, dict) or not isinstance(proof, dict) or not proof:
            raise AuthorityError("exact human decision and evidence are required")
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            aliases = self._escalation_scope(db, project_id, parent, assignment, fingerprint, revision)
            action, anchor = proposal.get("action"), proposal.get("anchor_attempt")
            event_id = "escalation:resolution:" + ("retry" if action == "retry" else "final")
            prior = db.execute("SELECT e.payload FROM events e JOIN attempts a ON a.project=e.project "
                               "AND a.assignment=e.assignment AND a.attempt_key=e.attempt_key "
                               "WHERE a.project=? AND a.parent=? AND a.assignment IN (?,?) "
                               "AND e.attempt_key=? AND e.event_id=?",
                               (project_id, parent, *aliases, anchor, event_id)).fetchone()
            if prior is not None:
                payload = {"kind": "escalation-resolution", "proposal": proposal,
                           "approval_id": approval_id, "proof": proof}
                if prior["payload"] != _json(payload):
                    raise AuthorityError("human resolution conflicts with protected history")
                self._approval(db, approval_id, project_id, parent, _fingerprint(proposal))
                return {"state": "already_recorded", "action": action, "unresolved": True}
            expected = self._escalation_proposal(db, project_id, parent, assignment, fingerprint, revision,
                                                 proposal.get("action"), proposal.get("retry_attempt"))
            if proposal != expected:
                raise AuthorityError("human resolution no longer matches the current escalation")
            self._approval(db, approval_id, project_id, parent, _fingerprint(proposal))
            if not callable(self._settlement_verifier) or self._settlement_verifier(proposal, "escalation_resolution", proof) is not True:
                raise AuthorityError("human escalation choice is not independently verified")
            attempt = db.execute("SELECT assignment FROM attempts WHERE project=? AND parent=? AND attempt_key=?",
                                 (project_id, parent, proposal["anchor_attempt"])).fetchone()
            payload = {"kind": "escalation-resolution", "proposal": proposal,
                       "approval_id": approval_id, "proof": proof}
            status = self._append_escalation_event(db, project_id, attempt["assignment"], proposal["anchor_attempt"],
                                                   event_id, payload, owner_generation)
            return {"state": status, "action": proposal["action"], "unresolved": True}

    def reserve(self, project_id, parent, assignment, attempt_key, owner_generation, fingerprint,
                checkout, base, phase, permitted_actions, *, selectors, resource_groups,
                user_capacity, host_capacity, isolation_verified, resources_complete, decision_snapshot, work_grant_id,
                host_request_digest=None):
        """Reserve after a current decision; unknown overlap is conservatively serial."""
        self._project(project_id)
        _require_texts(parent, assignment, attempt_key, fingerprint, checkout, base, phase)
        if (not isinstance(permitted_actions, (list, tuple)) or not permitted_actions
                or not all(_text(item) for item in permitted_actions)
                or not isinstance(selectors, (list, tuple)) or not selectors
                or not isinstance(resource_groups, (list, tuple)) or not all(_text(item) for item in resource_groups)
                or type(user_capacity) is not int or user_capacity < 1
                or type(host_capacity) is not int or host_capacity < 1
                or type(isolation_verified) is not bool or type(resources_complete) is not bool):
            raise AuthorityError("reservation facts are incomplete")
        actions = {"test": "edit_test", "implementation": "implement", "refactor": "refactor", "review": "request_review"}
        action = actions.get(phase)
        if action is None or action not in permitted_actions:
            raise AuthorityError("reservation phase is outside permitted actions")
        if phase != "test":
            raise AuthorityError("phase transitions require protected observation evidence; unsupported")
        literals, uncertain = _reservation_paths(selectors)
        for selector in selectors:
            try:
                validate_selector(selector)
            except ValueError as exc:
                raise AuthorityError("invalid approved selector") from exc
        groups = set(resource_groups) | _implicit_groups(literals)
        if not isinstance(decision_snapshot, dict) or decide(action, decision_snapshot).decision != "Allow":
            raise AuthorityError("current offline decision does not allow this phase")
        if (not isinstance(host_request_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", host_request_digest)
                or decision_snapshot.get("host_request_digest") != host_request_digest):
            raise AuthorityError("host request digest is invalid or differs from the decision")
        request, owner = decision_snapshot.get("request", {}), decision_snapshot.get("owner", {})
        if (request.get("project") != project_id or request.get("revision") != base or request.get("checkout") != checkout
                or owner.get("expected") != owner_generation or owner.get("supplied") != owner_generation):
            raise AuthorityError("reservation differs from decision scope")
        requested_files = request.get("files")
        if not isinstance(requested_files, (list, tuple)) or not requested_files:
            raise AuthorityError("concrete requested files are required")
        if any(not contained_path(Path(checkout), name) or not any(selector_matches(selector, name) for selector in selectors) for name in requested_files):
            raise AuthorityError("requested file is outside approved selectors or checkout")
        grant = decision_snapshot.get("grant")
        if not isinstance(grant, dict) or any(item not in grant.get("actions", []) for item in permitted_actions):
            raise AuthorityError("reservation exceeds grant actions")
        context = {"project": project_id, "parent": parent, "assignment": assignment, "attempt": attempt_key, "phase": phase}
        if not callable(self._settlement_verifier) or self._settlement_verifier(context, "phase_grant", decision_snapshot) is not True:
            raise AuthorityError("current host and scoped access are not independently verified")
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            approved = self._require_current_context(db, project_id, parent, assignment, fingerprint, decision_snapshot)
            approval_binding = self._launch_approvals(db, project_id, parent, assignment)
            work_hash = work_fingerprint(project_id, parent, assignment, attempt_key, checkout, base, phase, permitted_actions, selectors, requested_files)
            self._grant(db, project_id, parent, work_grant_id, "work", work_hash)
            if set(approved.get("touches", [])) != set(selectors):
                raise AuthorityError("selectors differ from approved intent")
            existing = db.execute("SELECT * FROM attempts WHERE project=? AND parent=? AND assignment=? AND attempt_key=?", (project_id, parent, assignment, attempt_key)).fetchone()
            if existing:
                expected = (fingerprint, checkout, base, phase, _json(list(permitted_actions)), _json(list(selectors)), _json(sorted(groups)))
                actual = tuple(existing[key] for key in ("fingerprint", "checkout", "base", "phase", "actions", "selectors", "groups_json"))
                if expected != actual or existing["generation"] != owner_generation:
                    raise AuthorityError("attempt key conflicts with protected history")
                launch_payload = {"assignment": assignment, "attempt_key": attempt_key, "checkout": checkout, "base": base,
                                  "phase": phase, "actor": request["actor"], "actions": list(permitted_actions),
                                  "selectors": list(selectors), **approval_binding}
                if host_request_digest is not None:
                    launch_payload["host_request_digest"] = host_request_digest
                operation = db.execute("SELECT payload FROM operations WHERE project=? AND parent=? AND operation_id=?",
                                       (project_id, parent, "launch:" + attempt_key)).fetchone()
                if operation is None or operation["payload"] != _json(launch_payload):
                    raise AuthorityError("attempt launch request conflicts with protected history")
                return {"state": existing["state"], "attempt_key": attempt_key, "operation_id": "launch:" + attempt_key, "launch_payload": launch_payload}
            self._require_escalation_retry(db, project_id, parent, assignment, fingerprint,
                                           approved["spec_revision"], attempt_key)
            active = db.execute("SELECT * FROM attempts WHERE project=? AND state!='released'", (project_id,)).fetchall()
            if len(active) >= min([user_capacity, host_capacity] + [min(row["user_capacity"], row["host_capacity"]) for row in active]):
                raise AuthorityError("capacity is exhausted")
            for row in active:
                other_paths, other_uncertain = _reservation_paths(json.loads(row["selectors"]))
                if (row["assignment"] == assignment or os.path.normcase(str(Path(row["checkout"]).resolve())).casefold() == os.path.normcase(str(Path(checkout).resolve())).casefold() or not isolation_verified
                        or not row["isolation"] or not resources_complete or not row["resources_complete"]
                        or uncertain or other_uncertain or {p.casefold() for p in literals} & {p.casefold() for p in other_paths} or groups & set(json.loads(row["groups_json"]))):
                    raise AuthorityError("reservation conflicts or independence is unproved")
            db.execute("INSERT INTO attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                project_id, parent, assignment, attempt_key, owner_generation, fingerprint, checkout, base, phase,
                _json(list(permitted_actions)), _json(list(selectors)), _json(sorted(groups)), user_capacity, host_capacity,
                int(isolation_verified), int(resources_complete), "reserved", None))
            self._append_escalation_event(db, project_id, assignment, attempt_key, "escalation:reservation",
                {"kind": "escalation-reservation", "project": project_id, "parent": parent,
                 "assignment": assignment, "attempt": attempt_key, "scope_fingerprint": fingerprint,
                 "revision": approved["spec_revision"]}, owner_generation)
            launch_id = "launch:" + attempt_key
            launch_payload = {"assignment": assignment, "attempt_key": attempt_key, "checkout": checkout, "base": base,
                              "phase": phase, "actor": request["actor"], "actions": list(permitted_actions),
                              "selectors": list(selectors), **approval_binding}
            if host_request_digest is not None:
                launch_payload["host_request_digest"] = host_request_digest
            db.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,?,?,?,?)", (project_id, parent, launch_id, "launch",
                       _json(launch_payload), _fingerprint(launch_payload), owner_generation, "prepared", None, None))
            return {"state": "reserved", "attempt_key": attempt_key, "operation_id": launch_id, "launch_payload": launch_payload}

    def advance_phase(self, project_id, parent, assignment, attempt_key, owner_generation,
                      phase, permitted_actions, decision_snapshot, *, work_grant_id):
        """Advance only on protected, independently observed ordered evidence.

        This updates a local record; actual host elevation must independently
        enforce the same scope, current identity and owner generation.
        """
        self._project(project_id)
        actions = {"implementation": "implement", "refactor": "refactor", "review": "request_review"}
        action = actions.get(phase)
        if action is None or not isinstance(permitted_actions, (list, tuple)) or action not in permitted_actions:
            raise AuthorityError("invalid phase or action scope")
        if not isinstance(decision_snapshot, dict) or decide(action, decision_snapshot).decision != "Allow":
            raise AuthorityError("current offline phase decision does not allow the transition")
        request, owner, cycle = (decision_snapshot.get(key, {}) for key in ("request", "owner", "cycle"))
        if not isinstance(cycle, dict) or not isinstance(request, dict) or not isinstance(owner, dict):
            raise AuthorityError("phase snapshot is incomplete")
        if request.get("project") != project_id or owner.get("expected") != owner_generation or owner.get("supplied") != owner_generation:
            raise AuthorityError("phase decision has a stale owner or project")
        grant = decision_snapshot.get("grant")
        if not isinstance(grant, dict) or any(item not in grant.get("actions", []) for item in permitted_actions):
            raise AuthorityError("phase actions exceed the grant")
        context = {"project": project_id, "parent": parent, "assignment": assignment, "attempt": attempt_key, "phase": phase}
        if not callable(self._settlement_verifier) or self._settlement_verifier(context, "phase_grant", decision_snapshot) is not True:
            raise AuthorityError("current host and scoped access are not independently verified")
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            attempt = db.execute("SELECT * FROM attempts WHERE project=? AND parent=? AND assignment=? AND attempt_key=?", (project_id, parent, assignment, attempt_key)).fetchone()
            required_state = "settled" if phase == "review" else "reserved"
            if attempt is None or attempt["state"] != required_state:
                raise AuthorityError("phase requires a current attempt with the appropriate writer settlement")
            valid_previous = {"implementation": ("test",), "refactor": ("implementation",), "review": ("implementation", "refactor")}
            if attempt["phase"] not in valid_previous[phase]:
                raise AuthorityError("invalid or repeated phase transition")
            launch = db.execute("SELECT * FROM operations WHERE project=? AND parent=? AND operation_id=?",
                                (project_id, parent, "launch:" + attempt_key)).fetchone()
            if (launch is None or launch["kind"] != "launch" or launch["generation"] != owner_generation
                    or launch["state"] != "completed" or launch["outcome"] != "completed"):
                raise AuthorityError("a protected completed launch is required")
            launch_payload = json.loads(launch["payload"])
            self._require_launch_approvals(db, project_id, parent, assignment, launch_payload)
            if (launch_payload.get("assignment") != assignment or launch_payload.get("attempt_key") != attempt_key
                    or launch_payload.get("actor") != request.get("actor")
                    or launch_payload.get("host_request_digest") != decision_snapshot.get("host_request_digest")):
                raise AuthorityError("phase actor or host request differs from the protected launch")
            if request.get("checkout") != attempt["checkout"] or request.get("revision") != attempt["base"]:
                raise AuthorityError("phase differs from the approved checkout or baseline")
            if cycle.get("attempt") != attempt_key or cycle.get("baseline") != attempt["base"]:
                raise AuthorityError("phase evidence belongs to another attempt or baseline")
            content = self._require_current_context(db, project_id, parent, assignment, attempt["fingerprint"],
                                                    decision_snapshot, accepting=True)
            if content.get("initial_state") != "ready-for-agent":
                raise AuthorityError("human-only work cannot receive a worker phase")
            selectors = json.loads(attempt["selectors"])
            files = request.get("files")
            if (not isinstance(files, (list, tuple)) or not files or any(
                    not contained_path(Path(attempt["checkout"]), name)
                    or not any(selector_matches(selector, name) for selector in selectors) for name in files)):
                raise AuthorityError("phase files exceed approved selectors")
            work_hash = work_fingerprint(project_id, parent, assignment, attempt_key, attempt["checkout"],
                                         attempt["base"], phase, permitted_actions, selectors, files)
            self._grant(db, project_id, parent, work_grant_id, "work", work_hash)
            evidence = cycle.get("evidence")
            if not isinstance(evidence, dict) or not _text(evidence.get("event_id")):
                raise AuthorityError("protected Red event reference is required")
            red = _load_observation(db, project_id, assignment, attempt_key, evidence["event_id"])
            _check_red(red, evidence, cycle, decision_snapshot["condition"]["current"], request["actor"])
            if phase in ("refactor", "review"):
                if not _text(cycle.get("green_event_id")) or not _text(cycle.get("implementation_event_id")):
                    raise AuthorityError("protected implementation and Green event references are required")
                implementation = _load_observation(db, project_id, assignment, attempt_key, cycle["implementation_event_id"])
                green = _load_observation(db, project_id, assignment, attempt_key, cycle["green_event_id"])
                _check_implementation(implementation, red, evidence["event_id"], cycle, request["actor"])
                _check_green(green, red, evidence["event_id"], cycle, request["actor"], implementation,
                             cycle["implementation_event_id"])
                if phase == "review":
                    _check_host_result(db, project_id, parent, assignment, attempt, launch_payload,
                                       request["actor"], cycle["candidate_revision"], green)
            db.execute("UPDATE attempts SET phase=?,actions=? WHERE project=? AND parent=? AND assignment=? AND attempt_key=?",
                       (phase, _json(list(permitted_actions)), project_id, parent, assignment, attempt_key))
            return {"state": phase, "attempt_key": attempt_key}

    def require_tracker_context(self, project_id, parent, assignment, owner_generation, fingerprint, snapshot, *, allow_closed=False):
        """Match independently captured current tracker facts to protected intent and policy."""
        self._project(project_id)
        if not isinstance(snapshot, dict):
            raise AuthorityError("captured tracker context is required")
        with self._transaction(owner_generation, readonly=True) as db:
            parent = self._parent(db, project_id, parent)
            self._require_current_context(db, project_id, parent, assignment, fingerprint, snapshot,
                                          accepting=True, allow_closed=allow_closed)
            return {"state": "verified"}

    def require_delivery(self, project_id, parent, assignment, attempt_key, owner_generation, review):
        """Recheck a review against the protected result and every observed cycle."""
        self._project(project_id)
        if not isinstance(review, dict):
            raise AuthorityError("protected review evidence is required")
        with self._transaction(owner_generation, readonly=True) as db:
            parent = self._parent(db, project_id, parent)
            return self._require_delivery_in_db(db, project_id, parent, assignment, attempt_key, review)

    def _require_delivery_in_db(self, db, project_id, parent, assignment, attempt_key, review):
        """Validate protected delivery inside an existing owner transaction."""
        attempt = db.execute("SELECT * FROM attempts WHERE project=? AND parent=? AND assignment=? AND attempt_key=?",
                             (project_id, parent, assignment, attempt_key)).fetchone()
        if attempt is None or attempt["state"] not in ("settled", "released") or attempt["phase"] != "review":
            raise AuthorityError("settled reviewed attempt is required")
        intent = db.execute("SELECT i.fingerprint,i.content,a.active FROM intents i JOIN approvals a ON a.id=i.approval_id "
                            "WHERE i.project=? AND i.parent=? AND (i.ticket_id=? OR i.local_ref=?)",
                            (project_id, parent, assignment, assignment)).fetchall()
        if len(intent) != 1 or not intent[0]["active"] or intent[0]["fingerprint"] != attempt["fingerprint"]:
            raise AuthorityError("reviewed intent is no longer approved")
        content = json.loads(intent[0]["content"])
        if content.get("initial_state") != "ready-for-agent":
            raise AuthorityError("human-only work cannot be accepted as an implementation")
        launch = db.execute("SELECT * FROM operations WHERE project=? AND parent=? AND operation_id=?",
                            (project_id, parent, "launch:" + attempt_key)).fetchone()
        if (launch is None or launch["kind"] != "launch" or launch["generation"] != attempt["generation"]
                or launch["state"] != "completed" or launch["outcome"] != "completed"):
            raise AuthorityError("protected completed launch is required")
        launch_payload = json.loads(launch["payload"])
        self._require_launch_approvals(db, project_id, parent, assignment, launch_payload)
        actor, head = launch_payload.get("actor"), review.get("head")
        if (review.get("implementer") != actor or review.get("host_result_event_id") != "host-result:" + attempt_key
                or not isinstance(head, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head)
                or review.get("spec_revision") != content.get("spec_revision")
                or review.get("baseline") != attempt["base"]):
            raise AuthorityError("review differs from the protected actor, result or specification")
        cycles = review.get("cycles")
        criteria_items = content.get("criteria", [])
        criteria = {item["id"]: item for item in criteria_items}
        if (not criteria or len(criteria) != len(criteria_items) or not isinstance(cycles, list) or len(cycles) != len(criteria)
                or any(not isinstance(cycle, dict) for cycle in cycles)
                or {cycle.get("condition") for cycle in cycles} != set(criteria)):
            raise AuthorityError("review must bind every approved condition")
        for item in cycles:
            red_id, impl_id, green_id = (item.get(key) for key in ("red_event_id", "implementation_event_id", "green_event_id"))
            if not all(_text(value) for value in (red_id, impl_id, green_id)):
                raise AuthorityError("protected cycle event references are required")
            red, implementation, green = (_load_observation(db, project_id, assignment, attempt_key, event_id)
                                          for event_id in (red_id, impl_id, green_id))
            cycle = {"attempt": attempt_key, "baseline": attempt["base"], "candidate_revision": head,
                     "verified_revision": head}
            evidence = {key: red.get(key) for key in ("condition_fingerprint", "attempt", "baseline", "sequence", "observation", "assurance")}
            _check_red(red, evidence, cycle, _fingerprint(criteria[item["condition"]]), actor)
            _check_implementation(implementation, red, red_id, cycle, actor)
            _check_green(green, red, red_id, cycle, actor, implementation, impl_id)
            _check_host_result(db, project_id, parent, assignment, attempt, launch_payload, actor, head, green)
            _check_review_cycle(item, red, implementation, green, content["spec_revision"], actor)
        return {"state": "verified", "head": head, "actor": actor}

    def get_reservation(self, project_id, parent, assignment, attempt_key):
        self._project(project_id)
        with self._connection() as db:
            parent = self._parent(db, project_id, parent)
            row = db.execute("SELECT * FROM attempts WHERE project=? AND parent=? AND assignment=? AND attempt_key=?", (project_id, parent, assignment, attempt_key)).fetchone()
            return None if row is None else dict(row)

    def require_phase(self, project_id, parent, assignment, attempt_key, owner_generation,
                      decision_snapshot, work_grant_id, *, writer_phase=None):
        """Revalidate a phase grant when accepting a result, including after settlement."""
        self._project(project_id)
        context = {"project": project_id, "parent": parent, "assignment": assignment,
                   "attempt": attempt_key, "phase": writer_phase}
        if not callable(self._settlement_verifier) or self._settlement_verifier(context, "phase_grant", decision_snapshot) is not True:
            raise AuthorityError("result source or scoped access is unverified")
        with self._transaction(owner_generation, readonly=True) as db:
            parent = self._parent(db, project_id, parent)
            return self._require_result_phase(db, project_id, parent, assignment, attempt_key,
                                              owner_generation, decision_snapshot, work_grant_id, writer_phase)

    def _require_result_phase(self, db, project_id, parent, assignment, attempt_key, owner_generation,
                              decision_snapshot, work_grant_id, writer_phase):
        if (not isinstance(decision_snapshot, dict)
                or decide("check_event", decision_snapshot).decision not in {"Allow", "Already recorded"}):
            raise AuthorityError("fresh result decision is required")
        request, owner, event = (decision_snapshot.get(key, {}) for key in ("request", "owner", "event"))
        if (request.get("project") != project_id or owner.get("expected") != owner_generation
                or owner.get("supplied") != owner_generation or event.get("project") != project_id
                or event.get("assignment") != assignment or event.get("attempt") != attempt_key):
            raise AuthorityError("result identity or owner is stale")
        attempt = db.execute("SELECT * FROM attempts WHERE project=? AND parent=? AND assignment=? AND attempt_key=?",
                             (project_id, parent, assignment, attempt_key)).fetchone()
        if attempt is None or attempt["state"] not in ("reserved", "settled"):
            raise AuthorityError("current or independently settled attempt is required")
        phase = writer_phase or attempt["phase"]
        if (phase != attempt["phase"] and not (attempt["phase"] == "review"
                and attempt["state"] == "settled" and phase in ("implementation", "refactor"))):
            raise AuthorityError("reported writer phase is not a permitted current or settled predecessor")
        expected_action = {"test": "edit_test", "implementation": "implement", "refactor": "refactor",
                           "review": "request_review"}.get(phase)
        actions = json.loads(attempt["actions"]) if phase == attempt["phase"] else [expected_action]
        if not expected_action or expected_action not in actions:
            raise AuthorityError("current phase actions are invalid")
        content = self._require_current_context(db, project_id, parent, assignment, attempt["fingerprint"],
                                                decision_snapshot, accepting=True)
        if content.get("initial_state") != "ready-for-agent":
            raise AuthorityError("human-only work cannot produce a worker result")
        launch = db.execute("SELECT kind,payload,generation,state,outcome FROM operations "
                            "WHERE project=? AND parent=? AND operation_id=?",
                            (project_id, parent, "launch:" + attempt_key)).fetchone()
        if (launch is None or launch["kind"] != "launch" or launch["generation"] != owner_generation
                or launch["state"] != "completed" or launch["outcome"] != "completed"):
            raise AuthorityError("protected completed launch is required for a result")
        launch_payload = json.loads(launch["payload"])
        self._require_launch_approvals(db, project_id, parent, assignment, launch_payload)
        if (request.get("checkout") != attempt["checkout"] or request.get("revision") != attempt["base"]
                or request.get("actor") != launch_payload.get("actor")
                or decision_snapshot.get("host_request_digest") != launch_payload.get("host_request_digest")):
            raise AuthorityError("result scope or actor differs from reservation")
        selectors, files = json.loads(attempt["selectors"]), request.get("files")
        if (not isinstance(files, (list, tuple)) or not files or any(
                not contained_path(Path(attempt["checkout"]), name)
                or not any(selector_matches(selector, name) for selector in selectors) for name in files)):
            raise AuthorityError("result files exceed approved selectors")
        fingerprint = work_fingerprint(project_id, parent, assignment, attempt_key, attempt["checkout"],
                                       attempt["base"], phase, actions, selectors, files)
        self._grant(db, project_id, parent, work_grant_id, "work", fingerprint)
        return {"state": attempt["state"], "phase": attempt["phase"], "writer_phase": phase,
                "attempt_key": attempt_key}

    def settle(self, project_id, parent, assignment, attempt_key, owner_generation, *, proof):
        self._project(project_id)
        if not isinstance(proof, dict):
            raise AuthorityError("independent settlement evidence is required")
        with self._transaction(owner_generation, allow_paused=True) as db:
            parent = self._parent(db, project_id, parent)
            row = db.execute("SELECT * FROM attempts WHERE project=? AND parent=? AND assignment=? AND attempt_key=?", (project_id, parent, assignment, attempt_key)).fetchone()
            if row is None:
                raise AuthorityError("attempt not found")
            if row["state"] in ("settled", "released"):
                if row["proof"] != _json(proof):
                    raise AuthorityError("settlement conflicts with protected history")
                return {"state": row["state"], "attempt_key": attempt_key}
            if not callable(self._settlement_verifier) or self._settlement_verifier(dict(row), "writer_settled", proof) is not True:
                raise AuthorityError("writer settlement is unverified")
            db.execute("UPDATE attempts SET state='settled',proof=? WHERE project=? AND parent=? AND assignment=? AND attempt_key=?", (_json(proof), project_id, parent, assignment, attempt_key))
            return {"state": "settled", "attempt_key": attempt_key}

    def release(self, project_id, parent, assignment, attempt_key, owner_generation, *, operation_id, grant_id, payload):
        self._project(project_id)
        with self._transaction(owner_generation) as db:
            parent = self._parent(db, project_id, parent)
            if (not isinstance(payload, dict) or payload.get("parent") != parent or payload.get("ticket") != assignment
                    or payload.get("attempt") != attempt_key):
                raise AuthorityError("release request does not identify the protected attempt")
            operation = db.execute("SELECT kind,payload,state,outcome FROM operations WHERE project=? AND parent=? "
                                   "AND operation_id=?", (project_id, parent, operation_id)).fetchone()
            if (operation is None or operation["kind"] != "release-claim" or operation["payload"] != _json(payload)
                    or operation["state"] != "completed" or operation["outcome"] != "completed"):
                raise AuthorityError("reconciled exact release authorization is required")
            self._grant(db, project_id, parent, grant_id, "effect",
                        effect_fingerprint(project_id, parent, operation_id, "release-claim", payload))
            row = db.execute("SELECT state,fingerprint FROM attempts WHERE project=? AND parent=? AND assignment=? AND attempt_key=?", (project_id, parent, assignment, attempt_key)).fetchone()
            if row is None or row["state"] not in ("settled", "released"):
                raise AuthorityError("verified writer settlement is required before release")
            approved = db.execute("SELECT i.fingerprint,a.active FROM intents i JOIN approvals a ON a.id=i.approval_id "
                                  "WHERE i.project=? AND i.parent=? AND (i.ticket_id=? OR i.local_ref=?)",
                                  (project_id, parent, assignment, assignment)).fetchall()
            if len(approved) != 1 or not approved[0]["active"] or approved[0]["fingerprint"] != row["fingerprint"]:
                raise AuthorityError("current approved scope is required for release")
            for operation in db.execute("SELECT parent,kind,payload,state FROM operations "
                                        "WHERE project=? AND state IN ('prepared','pending')", (project_id,)):
                if operation["state"] == "pending" or operation["kind"] != "launch":
                    raise AuthorityError("pending effects must be reconciled before release")
                try:
                    payload = json.loads(operation["payload"])
                except (TypeError, ValueError) as exc:
                    raise AuthorityError("prepared effect cannot be reconciled") from exc
                if (not isinstance(payload, dict) or not _text(payload.get("assignment"))
                        or not _text(payload.get("attempt_key"))
                        or payload["attempt_key"] == attempt_key or payload["assignment"] == assignment):
                    raise AuthorityError("the assignment's prepared launch must be reconciled before release")
            db.execute("UPDATE attempts SET state='released' WHERE project=? AND parent=? AND assignment=? AND attempt_key=?", (project_id, parent, assignment, attempt_key))
            return {"state": "released", "attempt_key": attempt_key}

    def prepare_transfer(self, project_id, transfer_id, recipient, owner_generation, *, scope_fingerprint, details, grant_id):
        self._project(project_id)
        _require_texts(transfer_id, recipient, scope_fingerprint)
        if (not isinstance(details, dict) or details.get("version") != 1
                or not all(_text(details.get(key)) for key in
                    ("parent", "scope_revision", "checkout", "base", "permission_limits", "expected_return", "claim_location"))
                or any(key not in details or (details[key] is not None and not _text(details[key])) for key in ("assignment", "attempt"))):
            raise AuthorityError("transfer scope is incomplete")
        encoded = _json(details)
        with self._transaction(owner_generation, allow_paused=True) as db:
            row = db.execute("SELECT * FROM transfers WHERE project=? AND transfer_id=?", (project_id, transfer_id)).fetchone()
            if row:
                if (row["recipient"], row["generation"], row["scope_fingerprint"], row["details"], row["grant_id"]) != (recipient, owner_generation, scope_fingerprint, encoded, grant_id):
                    raise AuthorityError("transfer identifier conflicts with protected history")
                return {"state": row["state"], "transfer_id": transfer_id}
            parent = self._parent(db, project_id, details["parent"])
            if not db.execute("SELECT 1 FROM approvals WHERE project=? AND parent=? AND fingerprint=? AND active=1", (project_id, parent, scope_fingerprint)).fetchone():
                raise AuthorityError("current protected transfer scope approval is required")
            payload = {"recipient": recipient, "scope_fingerprint": scope_fingerprint, "details": details}
            transfer_hash = effect_fingerprint(project_id, parent, "transfer:" + transfer_id, "owner-transfer", payload)
            self._grant(db, project_id, parent, grant_id, "effect", transfer_hash)
            paused = db.execute("SELECT value FROM meta WHERE key='paused'").fetchone()[0]
            if paused != "0":
                raise AuthorityError("another transfer is already pending")
            db.execute("INSERT INTO transfers VALUES (?,?,?,?,?,?,?,?,?)", (project_id, transfer_id, recipient, owner_generation, scope_fingerprint, encoded, "prepared", None, grant_id))
            db.execute("UPDATE meta SET value='1' WHERE key='paused'")
            return {"state": "prepared", "transfer_id": transfer_id}

    def ack_transfer(self, project_id, transfer_id, recipient, scope_fingerprint, owner_generation, *, proof):
        self._project(project_id)
        with self._transaction(owner_generation, allow_paused=True) as db:
            row = db.execute("SELECT * FROM transfers WHERE project=? AND transfer_id=?", (project_id, transfer_id)).fetchone()
            if row is None or row["state"] not in ("prepared", "acknowledged") or row["recipient"] != recipient or row["scope_fingerprint"] != scope_fingerprint:
                raise AuthorityError("transfer recipient or scope mismatch")
            if not isinstance(proof, dict):
                raise AuthorityError("recipient proof is required")
            if row["state"] == "acknowledged":
                if row["ack_proof"] != _json(proof):
                    raise AuthorityError("recipient acknowledgement conflicts with history")
                return {"state": "acknowledged", "transfer_id": transfer_id}
            if not callable(self._settlement_verifier) or self._settlement_verifier(dict(row), "recipient_acknowledged", proof) is not True:
                raise AuthorityError("recipient acknowledgement is not independently verified")
            db.execute("UPDATE transfers SET state='acknowledged',ack_proof=? WHERE project=? AND transfer_id=?", (_json(proof), project_id, transfer_id))
            return {"state": "acknowledged", "transfer_id": transfer_id}

    def commit_transfer(self, project_id, transfer_id, owner_generation):
        self._project(project_id)
        with self._transaction(owner_generation, allow_paused=True) as db:
            row = db.execute("SELECT * FROM transfers WHERE project=? AND transfer_id=?", (project_id, transfer_id)).fetchone()
            if row is None or row["state"] != "acknowledged" or row["generation"] != owner_generation:
                raise AuthorityError("current acknowledged transfer is required")
            details = json.loads(row["details"])
            parent = self._parent(db, project_id, details["parent"])
            if not db.execute("SELECT 1 FROM approvals WHERE project=? AND parent=? AND fingerprint=? AND active=1", (project_id, parent, row["scope_fingerprint"])).fetchone():
                raise AuthorityError("transfer scope approval is no longer current")
            payload = {"recipient": row["recipient"], "scope_fingerprint": row["scope_fingerprint"], "details": details}
            transfer_hash = effect_fingerprint(project_id, parent, "transfer:" + transfer_id, "owner-transfer", payload)
            self._grant(db, project_id, parent, row["grant_id"], "effect", transfer_hash)
            if db.execute("SELECT 1 FROM operations WHERE project=? AND state IN ('prepared','pending')", (project_id,)).fetchone():
                raise AuthorityError("pending operation blocks transfer")
            if db.execute("SELECT 1 FROM attempts WHERE project=? AND state NOT IN ('settled','released')", (project_id,)).fetchone():
                raise AuthorityError("unsettled writer blocks transfer")
            db.execute("UPDATE transfers SET state='consumed' WHERE project=? AND transfer_id=?", (project_id, transfer_id))
            db.execute("UPDATE grants SET active=0 WHERE project=?", (project_id,))
            db.execute("UPDATE meta SET value=? WHERE key='owner'", (row["recipient"],))
            db.execute("UPDATE meta SET value=? WHERE key='generation'", (str(owner_generation + 1),))
            db.execute("UPDATE meta SET value='0' WHERE key='paused'")
            return {"state": "transferred", "owner": row["recipient"], "generation": owner_generation + 1}

    def cancel_transfer(self, project_id, transfer_id, owner_generation):
        self._project(project_id)
        with self._transaction(owner_generation, allow_paused=True) as db:
            row = db.execute("SELECT state FROM transfers WHERE project=? AND transfer_id=?", (project_id, transfer_id)).fetchone()
            if row is None or row["state"] not in ("prepared", "acknowledged"):
                raise AuthorityError("no uncommitted transfer to cancel")
            db.execute("UPDATE transfers SET state='cancelled' WHERE project=? AND transfer_id=?", (project_id, transfer_id))
            db.execute("UPDATE meta SET value='0' WHERE key='paused'")
            return {"state": "cancelled", "transfer_id": transfer_id}


def _load_observation(db, project_id, assignment, attempt_key, event_id):
    row = db.execute("SELECT payload,fingerprint FROM events WHERE project=? AND assignment=? AND attempt_key=? AND event_id=?",
                     (project_id, assignment, attempt_key, event_id)).fetchone()
    if row is None or hashlib.sha256(row["payload"].encode("utf-8")).hexdigest() != row["fingerprint"]:
        raise AuthorityError("protected observer event is missing or corrupted")
    return json.loads(row["payload"])


def _check_red(red, evidence, cycle, condition, implementer):
    fields = ("condition_fingerprint", "attempt", "baseline", "sequence", "observation", "assurance")
    if (red.get("kind") != "red" or any(red.get(key) != evidence.get(key) for key in fields)
            or red.get("condition_fingerprint") != condition or red.get("attempt") != cycle.get("attempt")
            or red.get("baseline") != cycle.get("baseline") or red.get("source_revision") != cycle.get("baseline")
            or red.get("sequence") != "valid" or red.get("observation") != "intended_failure"
            or red.get("assurance") not in ("enforced", "witnessed") or red.get("actor") == implementer
            or not all(_text(red.get(key)) for key in ("actor", "test_fingerprint", "fixture_fingerprint", "runner_id", "selected_case", "observed_reason", "expected", "actual"))
            or red.get("expected") == red.get("actual")
            or type(red.get("execution_count")) is not int or red["execution_count"] < 1):
        raise AuthorityError("protected Red does not prove the current observed cycle")


def _check_implementation(implementation, red, red_id, cycle, implementer):
    if (implementation.get("kind") != "implementation" or implementation.get("red_event_id") != red_id
            or any(implementation.get(key) != red.get(key) for key in ("condition_fingerprint", "attempt", "baseline"))
            or implementation.get("actor") != implementer or implementation.get("source_revision") != cycle.get("candidate_revision")
            or implementation.get("assurance") not in ("enforced", "witnessed")
            or type(implementation.get("ordinal")) is not int or implementation["ordinal"] <= red["ordinal"]):
        raise AuthorityError("protected implementation evidence does not follow the current Red")


def _check_green(green, red, red_id, cycle, implementer, implementation, implementation_id):
    matching = ("condition_fingerprint", "attempt", "baseline", "test_fingerprint", "fixture_fingerprint", "runner_id", "selected_case")
    if (green.get("kind") != "green" or green.get("red_event_id") != red_id
            or any(green.get(key) != red.get(key) for key in matching)
            or green.get("implementation_event_id") != implementation_id
            or type(green.get("ordinal")) is not int or green["ordinal"] <= implementation["ordinal"]
            or green.get("observation") != "passed" or green.get("regressions") != "passed"
            or green.get("assurance") not in ("enforced", "witnessed")
            or not _text(green.get("actor")) or green.get("actor") == implementer
            or any(type(green.get(key)) is not int or green[key] != 0 for key in ("failures", "errors", "skipped"))
            or green.get("candidate_revision") != cycle.get("candidate_revision")
            or green.get("source_revision") != cycle.get("candidate_revision")
            or cycle.get("verified_revision") != cycle.get("candidate_revision")
            or type(green.get("execution_count")) is not int or green["execution_count"] < 1):
        raise AuthorityError("protected Green and regression evidence do not match this candidate")


def _check_host_result(db, project_id, parent, assignment, attempt, launch_payload, actor, head, green):
    event_id = "host-result:" + attempt["attempt_key"]
    result = _load_observation(db, project_id, assignment, attempt["attempt_key"], event_id)
    row = db.execute("SELECT generation FROM events WHERE project=? AND assignment=? AND attempt_key=? AND event_id=?",
                     (project_id, assignment, attempt["attempt_key"], event_id)).fetchone()
    returned = result.get("result")
    if (not isinstance(head, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head)
            or launch_payload.get("actor") != actor or row is None
            or row["generation"] != attempt["generation"] or result.get("kind") != "host_result"
            or result.get("generation") != attempt["generation"] or result.get("attempt") != attempt["attempt_key"]
            or result.get("recipient") != actor or result.get("request_digest") != launch_payload.get("host_request_digest")
            or not _text(result.get("request_digest")) or not isinstance(result.get("proof"), dict) or not result["proof"]
            or type(result.get("ordinal")) is not int or result["ordinal"] <= green["ordinal"]
            or not isinstance(returned, dict) or returned.get("recipient") != actor
            or returned.get("attempt_key") != attempt["attempt_key"] or returned.get("owner_generation") != attempt["generation"]
            or returned.get("handle") != result.get("handle") or not _text(result.get("handle"))
            or returned.get("phase") not in ("implementation", "refactor") or returned.get("revision") != head
            or returned.get("base") != attempt["base"] or returned.get("checkout") != attempt["checkout"]):
        raise AuthorityError("accepted host result does not match the reviewed candidate")


def _check_review_cycle(cycle, red, implementation, green, spec_revision, actor):
    red_summary, impl_summary, green_summary = (cycle.get(key) for key in ("red", "implementation", "green"))
    if not all(isinstance(item, dict) for item in (red_summary, impl_summary, green_summary)):
        raise AuthorityError("review cycle summary is incomplete")
    mapping = {"case": "selected_case", "test_fingerprint": "test_fingerprint",
               "fixture_fingerprint": "fixture_fingerprint", "runner": "runner_id"}
    if (cycle.get("actor") != actor or cycle.get("observer") != red.get("actor")
            or green.get("actor") != cycle.get("observer") or cycle.get("trust") != red.get("assurance")
            or cycle.get("spec_revision") != spec_revision or cycle.get("attempt") != red.get("attempt")
            or cycle.get("baseline") != red.get("baseline") or cycle.get("source_revision") != green.get("source_revision")
            or red_summary.get("sequence") != red["ordinal"] or impl_summary.get("sequence") != implementation["ordinal"]
            or green_summary.get("sequence") != green["ordinal"]
            or red_summary.get("outcome") != "fail" or red_summary.get("reason_kind") != "behavior"
            or red_summary.get("source_revision") != red.get("source_revision")
            or impl_summary.get("source_revision") != implementation.get("source_revision")
            or green_summary.get("outcome") != "pass" or green_summary.get("source_revision") != green.get("source_revision")
            or red_summary.get("reason") != red.get("observed_reason")
            or red_summary.get("expected") != red.get("expected") or red_summary.get("actual") != red.get("actual")
            or red_summary.get("executed") != red.get("execution_count")
            or green_summary.get("executed") != green.get("execution_count")
            or any(red_summary.get(key) != red.get(value) or green_summary.get(key) != green.get(value)
                   for key, value in mapping.items())):
        raise AuthorityError("review cycle summary differs from protected observations")


def _reservation_paths(selectors):
    literals, uncertain = set(), False
    for selector in selectors:
        if not _text(selector):
            raise AuthorityError("invalid selector")
        kind, sep, path = selector.partition(":")
        if not sep or kind not in ("literal", "glob") or not path or path.startswith("/") or "\\" in path:
            raise AuthorityError("selector must be explicit and repository-relative")
        if any(part in ("", ".", "..") for part in path.split("/")) or "\x00" in path:
            raise AuthorityError("selector escapes or names the repository root")
        if kind == "glob":
            uncertain = True
        else:
            literals.add(path)
    return literals, uncertain


def _implicit_groups(paths):
    groups = set()
    sets = (
        {"package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml"},
        {"pyproject.toml", "poetry.lock", "Pipfile", "Pipfile.lock", "requirements.txt", "uv.lock"},
        {"Cargo.toml", "Cargo.lock"}, {"go.mod", "go.sum"}, {"Gemfile", "Gemfile.lock"},
        {"composer.json", "composer.lock"},
    )
    for path in paths:
        parts = path.split("/")
        for index, names in enumerate(sets):
            if parts[-1] in names:
                groups.add("manifest:" + str(index))
        for index, part in enumerate(parts[:-1]):
            if part.lower() in ("migration", "migrations"):
                groups.add("migration:shared")
    return groups


def add_authority_commands(subparsers):
    parser = subparsers.add_parser("authority", help="inspect an injected protected authority")
    parser.add_argument("operation", choices=("status",))
    return parser


def handle_authority(args, *, authority_factory=None):
    if not callable(authority_factory):
        return {"status": "hold", "reason": "trusted authority integration is unavailable"}
    try:
        authority = authority_factory(Path(args.repo or ".").resolve())
        if not isinstance(authority, Authority):
            raise AuthorityError("authority factory did not return a protected Authority")
        return {"status": "ok", "owner": authority.owner_record()}
    except (AuthorityError, OSError, ValueError) as exc:
        return {"status": "hold", "reason": str(exc)}
