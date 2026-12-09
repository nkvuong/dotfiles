#!/usr/bin/env python3
"""Unit tests for dotsync.py covering all reliability invariants."""

from __future__ import annotations

import fcntl
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import dotsync  # noqa: E402


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_json(path: Path, payload: dict) -> None:
    write_text(path, json.dumps(payload, indent=2) + "\n")


class DotSyncTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.state = self.home / ".local" / "state" / "dotfiles"
        self.src = self.root / "src_repo"
        self.src.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(
        self,
        source: Path | None = None,
        os_name: str = "linux",
        snapshot_cl: str = "",
        dry_run: bool = False,
        show_diff: bool = False,
        status_only: bool = False,
        force: bool = False,
    ) -> tuple[dotsync.SyncReport, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        report = dotsync.run_sync(
            source_dir=source or self.src,
            home_dir=self.home,
            state_dir=self.state,
            target_os=os_name,
            snapshot_cl=snapshot_cl,
            dry_run=dry_run,
            show_diff=show_diff,
            status_only=status_only,
            force=force,
            out=out,
            err=err,
        )
        return report, out.getvalue(), err.getvalue()

    def test_initial_sync_atomic_write_permissions_and_idempotency(self) -> None:
        write_text(self.src / "common/home/zshrc", "# zshrc\n")
        write_text(self.src / "common/home/ssh/config", "Host *\n  ServerAliveInterval 60\n")
        write_text(self.src / "common/bin/helper", "#!/bin/sh\necho hi\n")
        write_text(self.src / "common/config/app/conf", "key=value\n")
        write_text(self.src / "common/config/app/hooks/pre-commit", "#!/bin/sh\nexit 0\n")
        write_json(
            self.src / "manifest-map.json",
            {
                "source_id": "personal",
                "trees": [
                    {
                        "src": "common/home",
                        "dst": "~",
                        "dot_prefix": True,
                        "exclude": ["ssh/**"],
                        "mode": "0644",
                    },
                    {
                        "src": "common/bin",
                        "dst": "~/.local/bin",
                        "mode": "0755",
                    },
                    {
                        "src": "common/config",
                        "dst": "~/.config",
                        "mode": "0644",
                        "mode_overrides": {"app/hooks/*": "0755"},
                    },
                ],
                "files": [
                    {
                        "src": "common/home/ssh/config",
                        "dst": "~/.ssh/config",
                        "mode": "0600",
                        "dir_mode": "0700",
                    }
                ],
            },
        )

        report, _, err = self._run(os_name="linux", snapshot_cl="123456")
        self.assertEqual(err, "")
        self.assertEqual(len(report.created), 5)
        self.assertFalse(report.has_conflicts)

        zshrc = self.home / ".zshrc"
        ssh_cfg = self.home / ".ssh/config"
        helper = self.home / ".local/bin/helper"
        hook = self.home / ".config/app/hooks/pre-commit"
        conf = self.home / ".config/app/conf"

        self.assertEqual(zshrc.read_text(encoding="utf-8"), "# zshrc\n")
        self.assertEqual(stat.S_IMODE(zshrc.lstat().st_mode), 0o644)
        self.assertEqual(stat.S_IMODE(ssh_cfg.lstat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.home / ".ssh").lstat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(helper.lstat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE(hook.lstat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE(conf.lstat().st_mode), 0o644)
        # Ensure ssh/config was excluded from dot_prefix tree (no ~/.ssh created twice)
        self.assertFalse((self.home / ".ssh" / "config.tmp").exists())
        leftover_tmps = [p for p in (self.home / ".ssh").iterdir() if p.name.startswith(".config.")]
        self.assertEqual(leftover_tmps, [])

        manifest = json.loads((self.state / "manifest-personal.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], 1)
        self.assertEqual(manifest["source_id"], "personal")
        self.assertEqual(manifest["snapshot_cl"], "123456")
        self.assertEqual(manifest["os"], "linux")
        self.assertIn(str(ssh_cfg), manifest["files"])
        self.assertEqual(manifest["files"][str(ssh_cfg)]["mode"], "0600")

        # Second run must be a pure no-op
        report2, _, _ = self._run(os_name="linux", snapshot_cl="123456")
        self.assertEqual(len(report2.unchanged), 5)
        self.assertEqual(report2.created, [])
        self.assertEqual(report2.updated, [])

    def test_os_remapping_linux_vs_darwin(self) -> None:
        write_text(self.src / "common/vscode/settings.json", '{"a": 1}\n')
        write_text(self.src / "linux/only.conf", "linux-only\n")
        write_text(self.src / "darwin/only.conf", "darwin-only\n")
        write_json(
            self.src / "manifest-map.json",
            {
                "source_id": "personal",
                "trees": [
                    {"src": "linux", "dst": "~/.config/os", "os": "linux", "mode": "0644"},
                    {"src": "darwin", "dst": "~/.config/os", "os": "darwin", "mode": "0644"},
                ],
                "files": [
                    {
                        "src": "common/vscode/settings.json",
                        "dst_linux": "~/.config/Code/User/settings.json",
                        "dst_darwin": "~/Library/Application Support/Code/User/settings.json",
                        "mode": "0644",
                    }
                ],
            },
        )

        # Test Linux
        linux_home = self.root / "home_linux"
        linux_home.mkdir()
        dotsync.run_sync(
            source_dir=self.src,
            home_dir=linux_home,
            state_dir=linux_home / ".local/state/dotfiles",
            target_os="linux",
            out=io.StringIO(),
            err=io.StringIO(),
        )
        self.assertTrue((linux_home / ".config/Code/User/settings.json").is_file())
        self.assertFalse((linux_home / "Library/Application Support/Code/User/settings.json").exists())
        self.assertEqual((linux_home / ".config/os/only.conf").read_text(), "linux-only\n")

        # Test macOS (darwin)
        darwin_home = self.root / "home_darwin"
        darwin_home.mkdir()
        dotsync.run_sync(
            source_dir=self.src,
            home_dir=darwin_home,
            state_dir=darwin_home / ".local/state/dotfiles",
            target_os="darwin",
            out=io.StringIO(),
            err=io.StringIO(),
        )
        self.assertTrue((darwin_home / "Library/Application Support/Code/User/settings.json").is_file())
        self.assertFalse((darwin_home / ".config/Code/User/settings.json").exists())
        self.assertEqual((darwin_home / ".config/os/only.conf").read_text(), "darwin-only\n")

    def test_three_way_upstream_update_when_unmodified_locally(self) -> None:
        write_text(self.src / "common/home/zshrc", "v1\n")
        write_json(
            self.src / "manifest-map.json",
            {
                "source_id": "personal",
                "trees": [{"src": "common/home", "dst": "~", "dot_prefix": True}],
            },
        )
        self._run()

        write_text(self.src / "common/home/zshrc", "v2\n")
        report, out, _ = self._run(show_diff=True)
        self.assertEqual(report.updated, [str(self.home / ".zshrc")])
        self.assertEqual((self.home / ".zshrc").read_text(), "v2\n")
        self.assertIn("-v1", out)
        self.assertIn("+v2", out)

    def test_three_way_conflict_refusal_and_force_backup(self) -> None:
        write_text(self.src / "common/home/zshrc", "upstream-v1\n")
        write_text(self.src / "common/home/tmux.conf", "tmux-v1\n")
        write_json(
            self.src / "manifest-map.json",
            {
                "source_id": "personal",
                "trees": [{"src": "common/home", "dst": "~", "dot_prefix": True}],
            },
        )
        self._run()

        # User edits .zshrc locally; upstream updates both .zshrc and .tmux.conf
        (self.home / ".zshrc").write_text("local-user-edit\n", encoding="utf-8")
        write_text(self.src / "common/home/zshrc", "upstream-v2\n")
        write_text(self.src / "common/home/tmux.conf", "tmux-v2\n")

        # Without --force: .zshrc MUST be refused with diff; clean .tmux.conf updates
        report, out, err = self._run(force=False)
        self.assertTrue(report.has_conflicts)
        self.assertEqual(report.local_modified, [str(self.home / ".zshrc")])
        self.assertEqual(report.updated, [str(self.home / ".tmux.conf")])
        self.assertEqual((self.home / ".zshrc").read_text(), "local-user-edit\n")
        self.assertEqual((self.home / ".tmux.conf").read_text(), "tmux-v2\n")
        self.assertIn("CONFLICT (local_modified)", err)
        self.assertIn("-local-user-edit", out)
        self.assertIn("+upstream-v2", out)

        # CLI main() must exit 1 on conflict
        rc = dotsync.main(
            ["--source", str(self.src), "--home", str(self.home), "--state-dir", str(self.state)]
        )
        self.assertEqual(rc, 1)

        # With --force: creates timestamped backup and atomically replaces
        report_force, _, _ = self._run(force=True)
        self.assertFalse(report_force.has_conflicts)
        self.assertEqual(report_force.forced, [str(self.home / ".zshrc")])
        self.assertEqual((self.home / ".zshrc").read_text(), "upstream-v2\n")
        self.assertEqual(len(report_force.backups), 1)
        backup_path = Path(report_force.backups[0][1])
        self.assertTrue(backup_path.is_file())
        self.assertIn(str(self.state / "backups"), str(backup_path))
        self.assertEqual(backup_path.read_text(), "local-user-edit\n")

    def test_untracked_preexisting_file_and_symlink_handling(self) -> None:
        write_text(self.home / ".zshrc", "existing-untracked\n")
        external_target = self.root / "external_target.conf"
        write_text(external_target, "do-not-modify-me\n")
        (self.home / ".tmux.conf").symlink_to(external_target)

        write_text(self.src / "common/home/zshrc", "managed-zshrc\n")
        write_text(self.src / "common/home/tmux.conf", "managed-tmux\n")
        write_json(
            self.src / "manifest-map.json",
            {
                "source_id": "personal",
                "trees": [{"src": "common/home", "dst": "~", "dot_prefix": True}],
            },
        )

        # Without --force both are refused
        report, _, _ = self._run(force=False)
        self.assertEqual(len(report.local_modified), 2)
        self.assertTrue((self.home / ".tmux.conf").is_symlink())

        # With --force both are backed up and atomically materialized as regular files
        report2, _, _ = self._run(force=True)
        self.assertEqual(len(report2.forced), 2)
        self.assertFalse((self.home / ".tmux.conf").is_symlink())
        self.assertEqual((self.home / ".tmux.conf").read_text(), "managed-tmux\n")
        self.assertEqual(external_target.read_text(), "do-not-modify-me\n")

    def test_mode_drift_repaired(self) -> None:
        write_text(self.src / "ssh/config", "Host *\n")
        write_json(
            self.src / "manifest-map.json",
            {
                "source_id": "personal",
                "files": [
                    {
                        "src": "ssh/config",
                        "dst": "~/.ssh/config",
                        "mode": "0600",
                        "dir_mode": "0700",
                    }
                ],
            },
        )
        self._run()
        os.chmod(self.home / ".ssh/config", 0o644)
        report, _, _ = self._run()
        self.assertEqual(report.updated, [str(self.home / ".ssh/config")])
        self.assertEqual(stat.S_IMODE((self.home / ".ssh/config").lstat().st_mode), 0o600)

    def test_cross_manifest_collision_aborts_before_any_write(self) -> None:
        # First sync personal layer
        write_text(self.src / "common/home/zshrc", "personal-zshrc\n")
        write_json(
            self.src / "manifest-map.json",
            {
                "source_id": "personal",
                "trees": [{"src": "common/home", "dst": "~", "dot_prefix": True}],
            },
        )
        self._run()

        # Second source layer collides on ~/.zshrc AND has a disjoint file ~/.extra
        overlay = self.root / "overlay_repo"
        write_text(overlay / "common/home/zshrc", "overlay-zshrc\n")
        write_text(overlay / "common/home/extra", "overlay-extra\n")
        write_json(
            overlay / "manifest-map.json",
            {
                "source_id": "overlay",
                "trees": [{"src": "common/home", "dst": "~", "dot_prefix": True}],
            },
        )

        with self.assertRaises(dotsync.DotSyncError) as ctx:
            self._run(source=overlay)
        self.assertIn("Cross-manifest collision", str(ctx.exception))
        self.assertIn("personal", str(ctx.exception))
        # Must abort before writing a single byte!
        self.assertFalse((self.home / ".extra").exists())
        self.assertEqual((self.home / ".zshrc").read_text(), "personal-zshrc\n")

    def test_intra_manifest_duplicate_destination_aborts(self) -> None:
        write_text(self.src / "common/home/ssh/config", "Host *\n")
        write_json(
            self.src / "manifest-map.json",
            {
                "source_id": "personal",
                "trees": [{"src": "common/home", "dst": "~", "dot_prefix": True}],
                "files": [{"src": "common/home/ssh/config", "dst": "~/.ssh/config"}],
            },
        )
        with self.assertRaises(dotsync.DotSyncError) as ctx:
            self._run()
        self.assertIn("Duplicate destination", str(ctx.exception))

    def test_safe_orphan_pruning_deletes_unmodified_and_preserves_modified(self) -> None:
        write_text(self.src / "common/config/keep.conf", "keep\n")
        write_text(self.src / "common/config/remove_clean.conf", "clean\n")
        write_text(self.src / "common/config/remove_dirty.conf", "orig\n")
        write_json(
            self.src / "manifest-map.json",
            {
                "source_id": "personal",
                "trees": [{"src": "common/config", "dst": "~/.config"}],
            },
        )
        self._run()

        # Locally modify remove_dirty.conf; delete both orphans from upstream
        (self.home / ".config/remove_dirty.conf").write_text("user-kept\n", encoding="utf-8")
        (self.src / "common/config/remove_clean.conf").unlink()
        (self.src / "common/config/remove_dirty.conf").unlink()

        report, _, err = self._run()
        self.assertEqual(report.pruned, [str(self.home / ".config/remove_clean.conf")])
        self.assertEqual(report.orphan_preserved, [str(self.home / ".config/remove_dirty.conf")])
        self.assertFalse((self.home / ".config/remove_clean.conf").exists())
        self.assertTrue((self.home / ".config/remove_dirty.conf").is_file())
        self.assertEqual((self.home / ".config/remove_dirty.conf").read_text(), "user-kept\n")
        self.assertIn("WARNING: upstream removed", err)

        manifest = json.loads((self.state / "manifest-personal.json").read_text(encoding="utf-8"))
        self.assertNotIn(str(self.home / ".config/remove_clean.conf"), manifest["files"])
        self.assertTrue(
            manifest["files"][str(self.home / ".config/remove_dirty.conf")]["removed_upstream"]
        )

    def test_empty_source_guard_aborts_without_pruning(self) -> None:
        write_text(self.src / "common/config/keep.conf", "keep\n")
        write_json(
            self.src / "manifest-map.json",
            {
                "source_id": "personal",
                "trees": [{"src": "common/config", "dst": "~/.config"}],
            },
        )
        self._run()

        # Empty out the source tree (simulates broken mount / empty cache)
        (self.src / "common/config/keep.conf").unlink()

        with self.assertRaises(dotsync.DotSyncError) as ctx:
            self._run()
        self.assertIn("Non-empty guard", str(ctx.exception))
        self.assertTrue((self.home / ".config/keep.conf").is_file())

    def test_dry_run_and_status_do_not_mutate(self) -> None:
        write_text(self.src / "common/home/zshrc", "hello\n")
        write_json(
            self.src / "manifest-map.json",
            {
                "source_id": "personal",
                "trees": [{"src": "common/home", "dst": "~", "dot_prefix": True}],
            },
        )

        report_dry, out_dry, _ = self._run(dry_run=True, show_diff=True)
        self.assertEqual(report_dry.created, [str(self.home / ".zshrc")])
        self.assertIn("[dry-run]", out_dry)
        self.assertFalse((self.home / ".zshrc").exists())
        self.assertFalse(self.state.exists())

        report_status, out_status, _ = self._run(status_only=True)
        self.assertEqual(report_status.created, [str(self.home / ".zshrc")])
        self.assertIn("Status [personal]", out_status)
        self.assertFalse((self.home / ".zshrc").exists())
        self.assertFalse(self.state.exists())

    def test_exclusive_flock_contention_timeout(self) -> None:
        lock_path = self.state / "sync.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(dotsync.DotSyncError) as ctx:
                with dotsync.acquire_lock(lock_path, timeout_seconds=0.15):
                    pass
            self.assertIn("Timed out", str(ctx.exception))
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

        # Once unlocked, lock acquisition succeeds immediately
        with dotsync.acquire_lock(lock_path, timeout_seconds=0.5):
            pass

    def test_cli_real_repo_sync_linux_and_darwin(self) -> None:
        for os_name, expected_vscode in (
            ("linux", ".config/Code/User/settings.json"),
            ("darwin", "Library/Application Support/Code/User/settings.json"),
        ):
            iso_home = self.root / f"real_{os_name}"
            iso_home.mkdir()
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(REPO_ROOT / "dotsync.py"),
                    "--source",
                    str(REPO_ROOT),
                    "--home",
                    str(iso_home),
                    "--os",
                    os_name,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=f"stderr={proc.stderr}\nstdout={proc.stdout}")
            self.assertTrue((iso_home / ".zshenv").is_file())
            self.assertTrue((iso_home / ".zshrc").is_file())
            self.assertTrue((iso_home / ".gitconfig").is_file())
            self.assertTrue((iso_home / ".ssh/config").is_file())
            self.assertEqual(stat.S_IMODE((iso_home / ".ssh/config").lstat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE((iso_home / ".ssh").lstat().st_mode), 0o700)
            self.assertTrue((iso_home / expected_vscode).is_file())
            self.assertTrue((iso_home / ".config/herdr/config.toml").is_file())
            if os_name == "darwin":
                self.assertTrue((iso_home / ".config/herdr/ghostty.config").is_file())
                self.assertTrue((iso_home / ".config/zsh/conf.d/80-herdr.zsh").is_file())
            else:
                self.assertFalse((iso_home / ".config/herdr/ghostty.config").exists())
                self.assertFalse((iso_home / ".config/zsh/conf.d/80-herdr.zsh").exists())
            self.assertTrue((iso_home / ".local/state/dotfiles/manifest-personal.json").is_file())


if __name__ == "__main__":
    unittest.main()
