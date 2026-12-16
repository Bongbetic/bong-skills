"""Synthetic migration cases; candidate and legacy files are read only as data."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401
import bong_migrate


class MigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root / "project"
        self.candidate = self.root / "candidate"
        self.project.mkdir()
        self.candidate.mkdir()
        for name in bong_migrate.REQUIRED_FILES:
            path = self.candidate / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"candidate: {name}\n", encoding="utf-8")

    def snapshot(self) -> dict[str, bytes]:
        return {str(p.relative_to(self.project)): p.read_bytes() for p in self.project.rglob("*") if p.is_file()}

    @staticmethod
    def stopped() -> dict:
        return {"actor": "operator", "processes": "settled", "queued_launches": "settled",
                "worktrees": "settled", "submission_rights_revoked": True, "evidence": "operator-observation"}

    @staticmethod
    def authorize(_project: Path, _action: str, _fingerprint: str, _evidence: dict) -> bool:
        return True  # Synthetic fixture; real hosts establish the boundary independently.

    def activate_candidate(self, candidate: Path) -> dict:
        preview = bong_migrate.preview(self.project, candidate)
        return bong_migrate.activate(self.project, candidate, preview["fingerprint"], self.stopped(),
                                     installation_authorizer=self.authorize)

    def next_candidate(self) -> Path:
        candidate = self.root / "next-candidate"
        shutil.copytree(self.candidate, candidate)
        (candidate / bong_migrate.REQUIRED_FILES[0]).write_text("next candidate\n", encoding="utf-8")
        return candidate

    def legacy_project(self) -> tuple[Path, bytes]:
        scripts = self.project / ".bong" / "scripts"
        scripts.mkdir(parents=True)
        for name in ("bong_common.py", "bong_flow.py", "bong_tracker.py", "bong_worktree.py", "bong_herdr.py"):
            (scripts / name).write_text("SCRIPT_VERSION = 9\n", encoding="utf-8")
        config = self.project / ".bong" / "config.json"
        contents = b'{"runtime":{"mode":"herdr"},"checks":{"test":"test command"}}\n'
        config.write_bytes(contents)
        return config, contents

    def recover_generation(self, generation: str, action: str = "restore", activation_id: str | None = None) -> dict:
        if activation_id is None:
            journal = json.loads((self.project / ".bong" / "runtime" / "journal.json").read_text())
            activation_id = journal["activation_id"]
        return bong_migrate.recover(self.project, action, {**self.stopped(), "generation": generation,
                                                           "activation_id": activation_id},
                                    installation_authorizer=self.authorize)

    def test_preview_does_not_write_and_refuses_unknown_writers(self) -> None:
        before = self.snapshot()
        preview = bong_migrate.preview(self.project, self.candidate)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(preview["classification"], "fresh")
        with self.assertRaises(ValueError):
            bong_migrate.activate(self.project, self.candidate, preview["fingerprint"], {})
        self.assertEqual(self.snapshot(), before)

    def test_activate_pins_verified_generation_and_repeat_has_no_conversion(self) -> None:
        preview = bong_migrate.preview(self.project, self.candidate)
        with self.assertRaises(ValueError):
            bong_migrate.activate(self.project, self.candidate, preview["fingerprint"], self.stopped())
        result = bong_migrate.activate(self.project, self.candidate, preview["fingerprint"], self.stopped(),
                                       installation_authorizer=self.authorize)
        self.assertEqual(result["status"], "active")
        self.assertEqual(bong_migrate.preview(self.project, self.candidate)["classification"], "current")

    def test_stale_preview_and_incomplete_generation_are_refused(self) -> None:
        preview = bong_migrate.preview(self.project, self.candidate)
        (self.candidate / bong_migrate.REQUIRED_FILES[0]).write_text("edited", encoding="utf-8")
        with self.assertRaises(ValueError):
            bong_migrate.activate(self.project, self.candidate, preview["fingerprint"], self.stopped(),
                                  installation_authorizer=self.authorize)
        self.assertEqual(self.snapshot(), {})

    def test_candidate_swap_after_locked_preview_never_starts_activation(self) -> None:
        approved = bong_migrate.preview(self.project, self.candidate)
        inventory = bong_migrate.inventory
        calls = 0

        def swap_before_staging(path: Path) -> dict:
            nonlocal calls
            calls += 1
            if calls == 3:
                (self.candidate / bong_migrate.REQUIRED_FILES[0]).write_text("swapped candidate\n")
            return inventory(path)

        with mock.patch.object(bong_migrate, "inventory", side_effect=swap_before_staging):
            with self.assertRaisesRegex(ValueError, "candidate.*approved"):
                bong_migrate.activate(self.project, self.candidate, approved["fingerprint"], self.stopped(),
                                      installation_authorizer=self.authorize)
        runtime = self.project / ".bong" / "runtime"
        self.assertFalse((runtime / "current.json").exists())
        self.assertFalse((runtime / "journal.json").exists())

    def test_target_edit_after_locked_preview_is_not_adopted_as_baseline(self) -> None:
        config, original = self.legacy_project()
        approved = bong_migrate.preview(self.project, self.candidate)
        snapshot = bong_migrate._project_snapshot
        calls = 0
        edit = b'{"runtime":{"mode":"herdr"},"checks":{"test":"late edit"}}\n'

        def edit_before_baseline(project: Path) -> dict:
            nonlocal calls
            calls += 1
            if calls == 3:
                config.write_bytes(edit)
            return snapshot(project)

        with mock.patch.object(bong_migrate, "_project_snapshot", side_effect=edit_before_baseline):
            with self.assertRaisesRegex(ValueError, "project changed"):
                bong_migrate.activate(self.project, self.candidate, approved["fingerprint"], self.stopped(),
                                      installation_authorizer=self.authorize)
        self.assertNotEqual(edit, original)
        self.assertEqual(config.read_bytes(), edit)
        runtime = self.project / ".bong" / "runtime"
        self.assertFalse((runtime / "current.json").exists())
        self.assertFalse((runtime / "journal.json").exists())

    def test_preview_refuses_config_changed_after_snapshot(self) -> None:
        config, original = self.legacy_project()
        snapshot = bong_migrate._project_snapshot
        edit = b'{"runtime":{"mode":"herdr"},"checks":{"test":"preview edit"}}\n'

        def edit_after_snapshot(project: Path) -> dict:
            observed = snapshot(project)
            config.write_bytes(edit)
            return observed

        with mock.patch.object(bong_migrate, "_project_snapshot", side_effect=edit_after_snapshot):
            with self.assertRaisesRegex(ValueError, "project changed.*preview"):
                bong_migrate.preview(self.project, self.candidate)
        self.assertNotEqual(edit, original)
        self.assertEqual(config.read_bytes(), edit)
        self.assertFalse((self.project / ".bong" / "runtime").exists())

    def test_staging_edit_is_preserved_and_recovery_does_not_overwrite_it(self) -> None:
        config, original = self.legacy_project()
        approved = bong_migrate.preview(self.project, self.candidate)
        self.assertEqual(approved["classification"], "legacy")
        edit = b'{"runtime":{"mode":"herdr"},"checks":{"test":"user edit"}}\n'
        copyfile = shutil.copyfile
        changed = False

        def edit_during_copy(source: Path, destination: Path) -> Path:
            nonlocal changed
            if not changed:
                changed = True
                config.write_bytes(edit)
            return copyfile(source, destination)

        with mock.patch.object(bong_migrate.shutil, "copyfile", side_effect=edit_during_copy):
            with self.assertRaisesRegex(ValueError, "project changed"):
                bong_migrate.activate(self.project, self.candidate, approved["fingerprint"], self.stopped(),
                                      installation_authorizer=self.authorize)
        self.assertNotEqual(edit, original)
        self.assertEqual(config.read_bytes(), edit)
        runtime = self.project / ".bong" / "runtime"
        self.assertFalse((runtime / "current.json").exists())
        journal = json.loads((runtime / "journal.json").read_text())
        self.assertEqual(journal["phase"], "preparing")
        with self.assertRaisesRegex(ValueError, "intervening project changes"):
            self.recover_generation(journal["generation"], activation_id=journal["activation_id"])
        self.assertEqual(config.read_bytes(), edit)

    def test_changed_staged_target_is_refused_before_pointer_switch(self) -> None:
        approved = bong_migrate.preview(self.project, self.candidate)
        verify = bong_migrate.verify_generation
        changed = False

        def modify_target(path: Path, expected: str) -> bool:
            nonlocal changed
            if path.parent.name == "generations" and not path.name.startswith(".staging-") and not changed:
                changed = True
                (path / bong_migrate.REQUIRED_FILES[0]).write_text("edited staged target\n")
            return verify(path, expected)

        with mock.patch.object(bong_migrate, "verify_generation", side_effect=modify_target):
            with self.assertRaisesRegex(ValueError, "generation"):
                bong_migrate.activate(self.project, self.candidate, approved["fingerprint"], self.stopped(),
                                      installation_authorizer=self.authorize)
        self.assertTrue(changed)
        runtime = self.project / ".bong" / "runtime"
        self.assertFalse((runtime / "current.json").exists())
        journal = json.loads((runtime / "journal.json").read_text())
        self.assertEqual(journal["phase"], "preparing")
        with self.assertRaisesRegex(ValueError, "generation"):
            self.recover_generation(journal["generation"], activation_id=journal["activation_id"])

    def test_previous_pointer_change_during_staging_is_not_overwritten(self) -> None:
        self.activate_candidate(self.candidate)
        candidate = self.next_candidate()
        approved = bong_migrate.preview(self.project, candidate)
        pointer = self.project / ".bong" / "runtime" / "current.json"
        changed_pointer = b'{"schema":1,"generation":"' + b"0" * 64 + b'"}\n'
        copyfile = shutil.copyfile
        changed = False

        def edit_pointer(source: Path, destination: Path) -> Path:
            nonlocal changed
            if not changed:
                changed = True
                pointer.write_bytes(changed_pointer)
            return copyfile(source, destination)

        with mock.patch.object(bong_migrate.shutil, "copyfile", side_effect=edit_pointer):
            with self.assertRaisesRegex(ValueError, "metadata changed"):
                bong_migrate.activate(self.project, candidate, approved["fingerprint"], self.stopped(),
                                      installation_authorizer=self.authorize)
        self.assertEqual(pointer.read_bytes(), changed_pointer)
        journal = json.loads((pointer.parent / "journal.json").read_text())
        self.assertEqual(journal["phase"], "preparing")
        with self.assertRaisesRegex(ValueError, "pointer"):
            self.recover_generation(journal["generation"], activation_id=journal["activation_id"])
        self.assertEqual(pointer.read_bytes(), changed_pointer)

    def test_journal_change_during_final_project_scan_is_not_overwritten(self) -> None:
        approved = bong_migrate.preview(self.project, self.candidate)
        runtime = self.project / ".bong" / "runtime"
        journal_path = runtime / "journal.json"
        target = runtime / "generations" / approved["generation"]
        snapshot = bong_migrate._project_snapshot
        changed = False

        def edit_journal_after_snapshot(project: Path) -> dict:
            nonlocal changed
            observed = snapshot(project)
            if target.exists() and not changed:
                changed = True
                journal = json.loads(journal_path.read_text())
                journal["external_note"] = "preserve this edit"
                journal_path.write_text(json.dumps(journal))
            return observed

        with mock.patch.object(bong_migrate, "_project_snapshot", side_effect=edit_journal_after_snapshot):
            with self.assertRaisesRegex(ValueError, "metadata changed"):
                bong_migrate.activate(self.project, self.candidate, approved["fingerprint"], self.stopped(),
                                      installation_authorizer=self.authorize)
        self.assertTrue(changed)
        self.assertEqual(json.loads(journal_path.read_text())["external_note"], "preserve this edit")
        self.assertFalse((runtime / "current.json").exists())

    def test_unchanged_legacy_target_activates_to_reconciliation(self) -> None:
        config, original = self.legacy_project()
        result = self.activate_candidate(self.candidate)
        self.assertEqual(result["status"], "reconciliation")
        self.assertNotEqual(config.read_bytes(), original)
        self.assertEqual(json.loads(config.read_text())["runtime"]["mode"], "single")

    def test_symlink_added_during_staging_blocks_the_switch(self) -> None:
        approved = bong_migrate.preview(self.project, self.candidate)
        copyfile = shutil.copyfile
        added = False

        def link_during_copy(source: Path, destination: Path) -> Path:
            nonlocal added
            if not added:
                added = True
                (self.project / ".bong" / "runtime" / "unexpected-link").symlink_to(self.root, target_is_directory=True)
            return copyfile(source, destination)

        with mock.patch.object(bong_migrate.shutil, "copyfile", side_effect=link_during_copy):
            with self.assertRaisesRegex(ValueError, "symlink"):
                bong_migrate.activate(self.project, self.candidate, approved["fingerprint"], self.stopped(),
                                      installation_authorizer=self.authorize)
        self.assertFalse((self.project / ".bong" / "runtime" / "current.json").exists())

    def test_unreadable_project_directory_fails_closed(self) -> None:
        def inaccessible(*_args: object, **kwargs: object) -> object:
            onerror = kwargs["onerror"]
            assert callable(onerror)
            onerror(PermissionError("inaccessible directory"))
            return iter(())

        with mock.patch.object(bong_migrate.os, "walk", side_effect=inaccessible):
            with self.assertRaisesRegex(ValueError, "inventory project"):
                bong_migrate.preview(self.project, self.candidate)

    def test_interruption_is_recovery_only_and_effect_blocks_restore(self) -> None:
        preview = bong_migrate.preview(self.project, self.candidate)
        result = bong_migrate.activate(self.project, self.candidate, preview["fingerprint"], self.stopped(),
                                       installation_authorizer=self.authorize)
        bong_migrate.mark_effect(self.project, "decision", "decision-1")
        with self.assertRaisesRegex(ValueError, "possible new-work effects"):
            self.recover_generation(result["generation"])

    def test_resume_holds_on_possible_effect_and_allows_a_clean_switch(self) -> None:
        first = self.activate_candidate(self.candidate)
        path = self.project / ".bong" / "runtime" / "journal.json"
        journal = json.loads(path.read_text())
        journal["phase"] = "switching"
        journal["effects"] = [{"kind": "launch", "reference": "unknown-outcome"}]
        path.write_text(json.dumps(journal))
        with self.assertRaisesRegex(ValueError, "possible new-work effects"):
            self.recover_generation(first["generation"], action="resume")
        journal["effects"] = []
        path.write_text(json.dumps(journal))
        self.assertEqual(self.recover_generation(first["generation"], action="resume")["status"], "active")

    def test_upgrade_restore_recovers_exact_prior_active_journal_and_config(self) -> None:
        config = self.project / ".bong" / "config.json"
        config.parent.mkdir()
        original = b'{\n  "runtime": {"mode": "single"},\n  "roles": {"advisor": {"enabled": true, "model": "A"}}\n}\n'
        config.write_bytes(original)
        first = self.activate_candidate(self.candidate)
        bong_migrate.mark_effect(self.project, "decision", "old-decision")
        runtime = self.project / ".bong" / "runtime"
        first_pointer = (runtime / "current.json").read_bytes()
        first_journal = (runtime / "journal.json").read_bytes()
        self.assertEqual(config.read_bytes(), original)

        second = self.activate_candidate(self.next_candidate())
        self.assertNotEqual(first["generation"], second["generation"])
        self.assertEqual(config.read_bytes(), original)
        result = self.recover_generation(second["generation"])
        self.assertEqual(result["status"], "restored")
        self.assertEqual((runtime / "current.json").read_bytes(), first_pointer)
        self.assertEqual((runtime / "journal.json").read_bytes(), first_journal)
        self.assertEqual(config.read_bytes(), original)
        self.assertEqual(bong_migrate.preview(self.project, self.candidate)["classification"], "current")
        before_replay = self.snapshot()
        with self.assertRaises(ValueError):
            self.recover_generation(second["generation"], activation_id=second["activation_id"])
        self.assertEqual(self.snapshot(), before_replay)

    def test_reusing_a_generation_does_not_reuse_old_recovery_authority(self) -> None:
        self.activate_candidate(self.candidate)
        candidate = self.next_candidate()
        second = self.activate_candidate(candidate)
        self.recover_generation(second["generation"], activation_id=second["activation_id"])
        later = self.activate_candidate(candidate)
        self.assertEqual(later["generation"], second["generation"])
        self.assertNotEqual(later["activation_id"], second["activation_id"])
        before_replay = self.snapshot()
        with self.assertRaises(ValueError):
            self.recover_generation(second["generation"], activation_id=second["activation_id"])
        self.assertEqual(self.snapshot(), before_replay)
        self.assertEqual(self.recover_generation(later["generation"], activation_id=later["activation_id"])["status"],
                         "restored")

    def test_interrupted_restore_stays_in_recovery_until_the_pair_is_restored(self) -> None:
        first = self.activate_candidate(self.candidate)
        runtime = self.project / ".bong" / "runtime"
        prior_journal = (runtime / "journal.json").read_bytes()
        second = self.activate_candidate(self.next_candidate())
        with mock.patch.object(bong_migrate, "_restore_previous_journal", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.recover_generation(second["generation"])
        self.assertEqual(json.loads((runtime / "current.json").read_text())["generation"], first["generation"])
        self.assertEqual(bong_migrate.preview(self.project, self.candidate)["classification"], "recovery")
        self.recover_generation(second["generation"])
        self.assertEqual((runtime / "journal.json").read_bytes(), prior_journal)
        self.assertEqual(bong_migrate.preview(self.project, self.candidate)["classification"], "current")

    def test_pointer_mismatch_and_modified_prior_backup_cannot_restore(self) -> None:
        first = self.activate_candidate(self.candidate)
        runtime = self.project / ".bong" / "runtime"
        second = self.activate_candidate(self.next_candidate())
        new_pointer = (runtime / "current.json").read_bytes()
        new_journal = (runtime / "journal.json").read_bytes()
        (runtime / "current.json").write_text(json.dumps({"schema": 1, "generation": first["generation"]}))
        switching = json.loads(new_journal)
        switching["phase"] = "switching"
        (runtime / "journal.json").write_text(json.dumps(switching))
        self.assertEqual(bong_migrate.preview(self.project, self.candidate)["classification"], "recovery")
        with self.assertRaisesRegex(ValueError, "pointer"):
            self.recover_generation(second["generation"], action="resume")
        (runtime / "current.json").write_bytes(new_pointer)
        (runtime / "journal.json").write_bytes(new_journal)
        journal = json.loads((runtime / "journal.json").read_text())
        backup = runtime / "backups" / journal["backup"] / "previous-journal.json"
        backup.write_text('{"schema":1,"phase":"active","generation":"tampered","effects":[]}')
        self.assertEqual(bong_migrate.preview(self.project, self.candidate)["classification"], "recovery")
        before = self.snapshot()
        with self.assertRaises(ValueError):
            self.recover_generation(second["generation"])
        self.assertEqual(self.snapshot(), before)

    def test_restored_journal_with_a_pointer_never_counts_as_current(self) -> None:
        first = self.activate_candidate(self.candidate)
        runtime = self.project / ".bong" / "runtime"
        journal_path = runtime / "journal.json"
        journal = json.loads(journal_path.read_text())
        journal["phase"] = "restored"
        journal_path.write_text(json.dumps(journal))
        self.assertEqual(bong_migrate.preview(self.project, self.candidate)["classification"], "recovery")
        with self.assertRaises(ValueError):
            self.recover_generation(first["generation"], action="resume")

    def test_previous_active_pair_must_have_supported_schema(self) -> None:
        self.activate_candidate(self.candidate)
        journal_path = self.project / ".bong" / "runtime" / "journal.json"
        original = journal_path.read_bytes()
        journal = json.loads(original)
        journal["schema"] = 99
        journal_path.write_text(json.dumps(journal))
        candidate = self.next_candidate()
        self.assertEqual(bong_migrate.preview(self.project, candidate)["classification"], "recovery")
        journal_path.write_bytes(original)
        self.assertEqual(bong_migrate.preview(self.project, candidate)["classification"], "upgrade")

    def test_boolean_pointer_schema_is_never_accepted_as_version_one(self) -> None:
        first = self.activate_candidate(self.candidate)
        pointer = self.project / ".bong" / "runtime" / "current.json"
        pointer.write_text(json.dumps({"schema": True, "generation": first["generation"]}))
        self.assertEqual(bong_migrate.preview(self.project, self.candidate)["classification"], "recovery")
        with self.assertRaises(ValueError):
            self.recover_generation(first["generation"])

    def test_duplicate_pointer_fields_require_reconciliation(self) -> None:
        first = self.activate_candidate(self.candidate)
        pointer = self.project / ".bong" / "runtime" / "current.json"
        pointer.write_text('{"schema":1,"schema":1,"generation":"' + first["generation"] + '"}')
        self.assertEqual(bong_migrate.preview(self.project, self.candidate)["classification"], "recovery")
        with self.assertRaises(ValueError):
            self.recover_generation(first["generation"])

    def test_missing_prior_backup_hash_never_guesses_the_previous_pair(self) -> None:
        self.activate_candidate(self.candidate)
        second = self.activate_candidate(self.next_candidate())
        journal_path = self.project / ".bong" / "runtime" / "journal.json"
        journal = json.loads(journal_path.read_text())
        del journal["previous_journal_hash"]
        journal_path.write_text(json.dumps(journal))
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "backup"):
            self.recover_generation(second["generation"])
        self.assertEqual(self.snapshot(), before)

    def test_missing_reconciliation_marker_cannot_resume_or_restore(self) -> None:
        self.activate_candidate(self.candidate)
        second = self.activate_candidate(self.next_candidate())
        journal_path = self.project / ".bong" / "runtime" / "journal.json"
        journal = json.loads(journal_path.read_text())
        del journal["legacy"]
        journal_path.write_text(json.dumps(journal))
        before = self.snapshot()
        with self.assertRaises(ValueError):
            self.recover_generation(second["generation"])
        self.assertEqual(self.snapshot(), before)

    def test_missing_backup_for_an_active_generation_blocks_another_upgrade(self) -> None:
        config = self.project / ".bong" / "config.json"
        config.parent.mkdir()
        config.write_text('{"runtime":{"mode":"single"}}\n')
        self.activate_candidate(self.candidate)
        runtime = self.project / ".bong" / "runtime"
        journal = json.loads((runtime / "journal.json").read_text())
        (runtime / "backups" / journal["backup"] / "config.json").unlink()
        self.assertEqual(bong_migrate.preview(self.project, self.next_candidate())["classification"], "recovery")

    def test_fresh_restoration_is_replay_safe(self) -> None:
        first = self.activate_candidate(self.candidate)
        self.assertEqual(self.recover_generation(first["generation"])["status"], "restored")
        runtime = self.project / ".bong" / "runtime"
        self.assertFalse((runtime / "current.json").exists())
        self.assertEqual(bong_migrate.preview(self.project, self.candidate)["classification"], "fresh")
        with self.assertRaises(ValueError):
            self.recover_generation(first["generation"])

    def test_missing_restored_checkpoint_backup_requires_reconciliation(self) -> None:
        first = self.activate_candidate(self.candidate)
        self.recover_generation(first["generation"])
        runtime = self.project / ".bong" / "runtime"
        journal = json.loads((runtime / "journal.json").read_text())
        shutil.rmtree(runtime / "backups" / journal["backup"])
        self.assertEqual(bong_migrate.preview(self.project, self.candidate)["classification"], "recovery")

    def test_removing_a_preserved_config_blocks_restoration(self) -> None:
        config = self.project / ".bong" / "config.json"
        config.parent.mkdir()
        config.write_text('{"runtime":{"mode":"single"}}\n')
        first = self.activate_candidate(self.candidate)
        config.unlink()
        with self.assertRaisesRegex(ValueError, "intervening project changes"):
            self.recover_generation(first["generation"])
        self.assertFalse(config.exists())

    def test_editing_the_active_generation_blocks_automatic_restoration(self) -> None:
        self.activate_candidate(self.candidate)
        second = self.activate_candidate(self.next_candidate())
        runtime = self.project / ".bong" / "runtime"
        edited = runtime / "generations" / second["generation"] / bong_migrate.REQUIRED_FILES[0]
        edited.write_text("user edit\n")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "generation"):
            self.recover_generation(second["generation"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(edited.read_text(), "user edit\n")

    def test_retired_executable_is_never_loaded_during_preview(self) -> None:
        legacy = self.project / ".bong" / "scripts" / "bong_herdr.py"
        legacy.parent.mkdir(parents=True)
        legacy.write_text("raise AssertionError('legacy imported')\n", encoding="utf-8")
        result = bong_migrate.preview(self.project, self.candidate)
        self.assertIn(result["classification"], {"legacy", "mixed"})
        self.assertEqual(json.loads(json.dumps(result))["legacy_present"], True)

    def test_partial_legacy_install_and_missing_journal_require_reconciliation(self) -> None:
        scripts = self.project / ".bong" / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "bong_flow.py").write_text("SCRIPT_VERSION = 9\n", encoding="utf-8")
        self.assertEqual(bong_migrate.preview(self.project, self.candidate)["classification"], "mixed")
        runtime = self.project / ".bong" / "runtime"
        runtime.mkdir()
        (runtime / "current.json").write_text('{"generation":"unknown"}', encoding="utf-8")
        self.assertEqual(bong_migrate.preview(self.project, self.candidate)["classification"], "recovery")

    def test_symlinked_managed_directory_never_gets_written(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        (self.project / ".bong").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            bong_migrate.preview(self.project, self.candidate)
        self.assertEqual(list(outside.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
