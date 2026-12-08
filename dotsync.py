#!/usr/bin/env python3
"""Zero-dependency atomic dotfiles synchronization engine (Python 3.9+ stdlib)."""

from __future__ import annotations

import argparse
import contextlib
from dataclasses import dataclass
from datetime import datetime, timezone
import difflib
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import sys
import tempfile
import time
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple


MANIFEST_VERSION = 1
DEFAULT_FILE_MODE = "0644"
LOCK_TIMEOUT_SECONDS = 10.0
SOURCE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class DotSyncError(RuntimeError):
    """Fatal synchronization or validation error."""


@dataclass(frozen=True)
class SourceEntry:
    rel_src: str
    src_path: Path
    dst_path: Path
    mode: int
    dir_mode: Optional[int]
    data: bytes
    sha256: str


@dataclass
class SyncReport:
    source_id: str
    os_name: str
    snapshot_cl: str
    created: List[str]
    updated: List[str]
    forced: List[str]
    unchanged: List[str]
    local_modified: List[str]
    pruned: List[str]
    orphan_preserved: List[str]
    backups: List[Tuple[str, str]]

    @property
    def has_conflicts(self) -> bool:
        return bool(self.local_modified)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_mode(mode_value: Any, field_name: str = "mode") -> int:
    if not isinstance(mode_value, str) or not re.fullmatch(r"[0-7]{3,4}", mode_value):
        raise DotSyncError(f"Invalid octal {field_name}: {mode_value!r}")
    return int(mode_value, 8)


def format_mode(mode: int) -> str:
    return f"{stat.S_IMODE(mode):04o}"


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Convert a POSIX path glob (supporting **, *, ?) into a compiled regex."""
    norm = pattern.lstrip("./") if pattern.startswith("./") else pattern
    out: List[str] = ["^"]
    i = 0
    n = len(norm)
    while i < n:
        if norm[i : i + 3] == "**/":
            out.append("(?:.+/)?")
            i += 3
        elif norm[i : i + 2] == "**":
            out.append(".*")
            i += 2
        elif norm[i] == "*":
            out.append("[^/]*")
            i += 1
        elif norm[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(norm[i]))
            i += 1
    out.append("$")
    return re.compile("".join(out))


def glob_match(rel_posix: str, pattern: str) -> bool:
    norm_path = rel_posix.lstrip("./") if rel_posix.startswith("./") else rel_posix
    return glob_to_regex(pattern).match(norm_path) is not None


def expand_home(raw_path: str, home_dir: Path) -> Path:
    if raw_path == "~":
        base = home_dir
    elif raw_path.startswith("~/"):
        base = home_dir / raw_path[2:]
    else:
        p = Path(raw_path)
        base = p if p.is_absolute() else (home_dir / p)
    return Path(os.path.normpath(str(base)))


def os_matches(rule_os: Any, target_os: str) -> bool:
    if rule_os is None:
        return True
    if isinstance(rule_os, str):
        return rule_os.lower() == target_os
    if isinstance(rule_os, list):
        return any(isinstance(item, str) and item.lower() == target_os for item in rule_os)
    raise DotSyncError(f"Invalid 'os' filter value: {rule_os!r}")


def resolve_rule_dst(rule: Dict[str, Any], target_os: str, home_dir: Path) -> Optional[Path]:
    os_key = f"dst_{target_os}"
    if os_key in rule and rule[os_key]:
        return expand_home(str(rule[os_key]), home_dir)
    if "dst" in rule and rule["dst"]:
        return expand_home(str(rule["dst"]), home_dir)
    if any(k.startswith("dst_") for k in rule):
        return None
    raise DotSyncError(f"Mapping rule missing 'dst' or '{os_key}': {rule!r}")


@contextlib.contextmanager
def acquire_lock(lock_path: Path, timeout_seconds: float = LOCK_TIMEOUT_SECONDS) -> Iterator[None]:
    """Invariant 1: Serialize concurrent runs via fcntl.flock with timeout."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    deadline = time.monotonic() + timeout_seconds
    acquired = False
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                if time.monotonic() >= deadline:
                    raise DotSyncError(
                        f"Timed out after {timeout_seconds:.1f}s waiting for lock {lock_path}"
                    ) from exc
                time.sleep(0.05)
        yield
    finally:
        if acquired:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def load_source_entries(
    source_root: Path,
    home_dir: Path,
    target_os: str,
) -> Tuple[str, List[SourceEntry]]:
    """Invariant 2: Pre-load all source files into memory and enforce non-empty guard."""
    map_path = source_root / "manifest-map.json"
    if not map_path.is_file():
        raise DotSyncError(f"Missing manifest-map.json at {map_path}")

    try:
        mapping = json.loads(map_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DotSyncError(f"Failed to read {map_path}: {exc}") from exc

    if not isinstance(mapping, dict):
        raise DotSyncError(f"{map_path} must contain a JSON object")

    source_id = mapping.get("source_id")
    if not isinstance(source_id, str) or not SOURCE_ID_RE.match(source_id):
        raise DotSyncError(
            f"Invalid 'source_id' in {map_path}: {source_id!r} (must match {SOURCE_ID_RE.pattern})"
        )

    entries: List[SourceEntry] = []
    seen_dsts: Dict[str, str] = {}

    def register_entry(
        src_path: Path,
        dst_path: Path,
        mode: int,
        dir_mode: Optional[int],
    ) -> None:
        rel_src = src_path.relative_to(source_root).as_posix()
        dst_key = os.path.normpath(str(dst_path))
        if dst_key in seen_dsts:
            raise DotSyncError(
                f"Duplicate destination in '{source_id}' manifest-map.json: "
                f"{dst_key} mapped by both '{seen_dsts[dst_key]}' and '{rel_src}'"
            )
        try:
            data = src_path.read_bytes()
        except OSError as exc:
            raise DotSyncError(f"Failed to read source file {src_path}: {exc}") from exc
        seen_dsts[dst_key] = rel_src
        entries.append(
            SourceEntry(
                rel_src=rel_src,
                src_path=src_path,
                dst_path=Path(dst_key),
                mode=mode,
                dir_mode=dir_mode,
                data=data,
                sha256=sha256_bytes(data),
            )
        )

    for tree in mapping.get("trees", []):
        if not isinstance(tree, dict):
            raise DotSyncError(f"Invalid tree rule in {map_path}: {tree!r}")
        if not os_matches(tree.get("os"), target_os):
            continue
        dst_root = resolve_rule_dst(tree, target_os, home_dir)
        if dst_root is None:
            continue

        src_rel = tree.get("src")
        if not isinstance(src_rel, str) or not src_rel:
            raise DotSyncError(f"Tree rule missing 'src': {tree!r}")
        src_dir = source_root / src_rel
        if not src_dir.is_dir():
            if tree.get("optional", False):
                continue
            raise DotSyncError(f"Source tree directory does not exist: {src_dir}")

        dot_prefix = bool(tree.get("dot_prefix", False))
        excludes: Sequence[str] = tree.get("exclude", []) or []
        includes: Sequence[str] = tree.get("include", []) or []
        default_mode = parse_mode(tree.get("mode", DEFAULT_FILE_MODE), "mode")
        dir_mode = (
            parse_mode(tree["dir_mode"], "dir_mode")
            if tree.get("dir_mode") is not None
            else None
        )
        raw_overrides = tree.get("mode_overrides", {}) or {}
        if not isinstance(raw_overrides, dict):
            raise DotSyncError(f"Invalid 'mode_overrides' in tree rule: {tree!r}")
        mode_overrides: List[Tuple[str, int]] = [
            (str(pat), parse_mode(m_val, f"mode_overrides[{pat!r}]"))
            for pat, m_val in raw_overrides.items()
        ]

        for dirpath, dirnames, filenames in os.walk(src_dir):
            dirnames.sort()
            filenames.sort()
            cur_dir = Path(dirpath)
            for fname in filenames:
                src_file = cur_dir / fname
                rel_in_tree = src_file.relative_to(src_dir).as_posix()
                if any(glob_match(rel_in_tree, pat) for pat in excludes):
                    continue
                if includes and not any(glob_match(rel_in_tree, pat) for pat in includes):
                    continue

                file_mode = default_mode
                for pat, ov_mode in mode_overrides:
                    if glob_match(rel_in_tree, pat):
                        file_mode = ov_mode
                        break

                rel_parts = rel_in_tree.split("/")
                if dot_prefix and not rel_parts[0].startswith("."):
                    rel_parts[0] = "." + rel_parts[0]
                dst_path = Path(os.path.normpath(str(dst_root.joinpath(*rel_parts))))
                register_entry(src_file, dst_path, file_mode, dir_mode)

    for file_rule in mapping.get("files", []):
        if not isinstance(file_rule, dict):
            raise DotSyncError(f"Invalid file rule in {map_path}: {file_rule!r}")
        if not os_matches(file_rule.get("os"), target_os):
            continue
        dst_path = resolve_rule_dst(file_rule, target_os, home_dir)
        if dst_path is None:
            continue

        src_rel = file_rule.get("src")
        if not isinstance(src_rel, str) or not src_rel:
            raise DotSyncError(f"File rule missing 'src': {file_rule!r}")
        src_file = source_root / src_rel
        if not src_file.is_file():
            if file_rule.get("optional", False):
                continue
            raise DotSyncError(f"Source file does not exist: {src_file}")

        file_mode = parse_mode(file_rule.get("mode", DEFAULT_FILE_MODE), "mode")
        dir_mode = (
            parse_mode(file_rule["dir_mode"], "dir_mode")
            if file_rule.get("dir_mode") is not None
            else None
        )
        register_entry(src_file, dst_path, file_mode, dir_mode)

    if not entries:
        raise DotSyncError(
            f"Non-empty guard aborted sync: 0 source files collected from {source_root} "
            f"(source_id={source_id}, os={target_os})"
        )

    entries.sort(key=lambda e: str(e.dst_path))
    return source_id, entries


def load_manifest(manifest_path: Path) -> Dict[str, Any]:
    if not manifest_path.is_file():
        return {"version": MANIFEST_VERSION, "files": {}}
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DotSyncError(f"Failed to parse state manifest {manifest_path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("files", {}), dict):
        raise DotSyncError(f"Malformed state manifest {manifest_path}")
    return data


def check_cross_manifest_collisions(
    source_id: str,
    entries: Sequence[SourceEntry],
    state_dir: Path,
) -> None:
    """Invariant 3: Abort before mutating if any destination overlaps a sibling manifest."""
    if not state_dir.is_dir():
        return

    own_name = f"manifest-{source_id}.json"
    active_dsts = {os.path.normpath(str(e.dst_path)) for e in entries}
    collisions: List[Tuple[str, str]] = []

    for sibling_path in sorted(state_dir.glob("manifest-*.json")):
        if sibling_path.name == own_name:
            continue
        sibling_data = load_manifest(sibling_path)
        sibling_id = str(sibling_data.get("source_id", sibling_path.stem))
        sibling_files = sibling_data.get("files", {})
        sibling_dsts = {os.path.normpath(k) for k in sibling_files.keys()}
        for overlap in sorted(active_dsts & sibling_dsts):
            collisions.append((overlap, sibling_id))

    if collisions:
        lines = [
            f"Cross-manifest collision detected while syncing '{source_id}' "
            "(aborting before writing any files):"
        ]
        for path_str, sibling_id in collisions:
            lines.append(f"  - {path_str} (already owned by '{sibling_id}')")
        raise DotSyncError("\n".join(lines))


def ensure_parent_dirs(dst: Path, dir_mode: Optional[int], home_dir: Path) -> None:
    parent = dst.parent
    missing: List[Path] = []
    cur = parent
    while not cur.exists():
        missing.append(cur)
        if cur.parent == cur:
            break
        cur = cur.parent

    if missing:
        parent.mkdir(parents=True, exist_ok=True)
        if dir_mode is not None:
            for created_dir in reversed(missing):
                if created_dir != home_dir:
                    os.chmod(created_dir, dir_mode)

    if dir_mode is not None and parent != home_dir:
        os.chmod(parent, dir_mode)


def atomic_write(
    dst: Path,
    data: bytes,
    mode: int,
    dir_mode: Optional[int],
    home_dir: Path,
) -> None:
    """Invariant 5: mkstemp -> write -> flush -> fchmod -> fsync -> os.replace."""
    ensure_parent_dirs(dst, dir_mode, home_dir)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", dir=str(dst.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fchmod(handle.fileno(), mode)
            os.fsync(handle.fileno())
        os.replace(tmp_path, dst)
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def backup_existing_file(
    dst: Path,
    home_dir: Path,
    state_dir: Path,
    backup_stamp: str,
) -> Path:
    try:
        rel = dst.relative_to(home_dir)
    except ValueError:
        rel = Path(str(dst).lstrip("/"))

    bak_path = state_dir / "backups" / backup_stamp / rel
    bak_path.parent.mkdir(parents=True, exist_ok=True)

    if dst.is_symlink():
        if dst.exists():
            shutil.copy2(dst, bak_path)
        else:
            target = os.readlink(dst)
            bak_path = bak_path.with_name(bak_path.name + ".symlink")
            bak_path.write_text(target + "\n", encoding="utf-8")
    else:
        shutil.copy2(dst, bak_path)
    return bak_path


def format_unified_diff(local_bytes: bytes, src_bytes: bytes, dst_label: str, src_label: str) -> str:
    if b"\x00" in local_bytes or b"\x00" in src_bytes:
        return f"Binary files {dst_label} and {src_label} differ\n"
    local_lines = local_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
    src_lines = src_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
    diff_iter = difflib.unified_diff(
        local_lines,
        src_lines,
        fromfile=f"local:{dst_label}",
        tofile=f"source:{src_label}",
    )
    return "".join(diff_iter)


def write_manifest_atomic(
    manifest_path: Path,
    source_id: str,
    source_root: Path,
    snapshot_cl: str,
    target_os: str,
    files_map: Dict[str, Dict[str, Any]],
    home_dir: Path,
) -> None:
    payload = {
        "version": MANIFEST_VERSION,
        "source_id": source_id,
        "source_root": str(source_root),
        "snapshot_cl": snapshot_cl,
        "os": target_os,
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "files": dict(sorted(files_map.items())),
    }
    encoded = (json.dumps(payload, indent=2, sort_keys=False) + "\n").encode("utf-8")
    atomic_write(manifest_path, encoded, 0o644, None, home_dir)


def run_sync(
    source_dir: Path,
    home_dir: Path,
    state_dir: Path,
    target_os: str,
    snapshot_cl: str = "",
    dry_run: bool = False,
    show_diff: bool = False,
    status_only: bool = False,
    force: bool = False,
    out: Any = None,
    err: Any = None,
) -> SyncReport:
    out_stream = out if out is not None else sys.stdout
    err_stream = err if err is not None else sys.stderr

    source_root = source_dir.expanduser().resolve()
    resolved_home = home_dir.expanduser().resolve()
    resolved_state = state_dir.expanduser().resolve()
    mutating = not dry_run and not status_only

    source_id, entries = load_source_entries(source_root, resolved_home, target_os)

    def _execute() -> SyncReport:
        check_cross_manifest_collisions(source_id, entries, resolved_state)

        manifest_path = resolved_state / f"manifest-{source_id}.json"
        prev_manifest = load_manifest(manifest_path)
        prev_files: Dict[str, Dict[str, Any]] = prev_manifest.get("files", {})
        new_files: Dict[str, Dict[str, Any]] = {}

        backup_stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        report = SyncReport(
            source_id=source_id,
            os_name=target_os,
            snapshot_cl=snapshot_cl,
            created=[],
            updated=[],
            forced=[],
            unchanged=[],
            local_modified=[],
            pruned=[],
            orphan_preserved=[],
            backups=[],
        )

        # Invariant 4 & 5: Strict 3-way SHA-256 reconciliation + atomic writes
        for entry in entries:
            dst = entry.dst_path
            dst_key = str(dst)
            prev_info = prev_files.get(dst_key)
            prev_sha = prev_info.get("sha256") if isinstance(prev_info, dict) else None
            desired_meta = {
                "rel_src": entry.rel_src,
                "sha256": entry.sha256,
                "mode": format_mode(entry.mode),
            }

            if not os.path.lexists(dst):
                report.created.append(dst_key)
                if show_diff:
                    diff_text = format_unified_diff(b"", entry.data, dst_key, entry.rel_src)
                    if diff_text:
                        out_stream.write(diff_text)
                if mutating:
                    atomic_write(dst, entry.data, entry.mode, entry.dir_mode, resolved_home)
                new_files[dst_key] = desired_meta
                continue

            if dst.is_symlink():
                local_bytes = dst.read_bytes() if dst.exists() else b""
                if force:
                    report.forced.append(dst_key)
                    if show_diff:
                        diff_text = format_unified_diff(
                            local_bytes, entry.data, dst_key, entry.rel_src
                        )
                        if diff_text:
                            out_stream.write(diff_text)
                    if mutating:
                        bak = backup_existing_file(dst, resolved_home, resolved_state, backup_stamp)
                        report.backups.append((dst_key, str(bak)))
                        atomic_write(dst, entry.data, entry.mode, entry.dir_mode, resolved_home)
                    new_files[dst_key] = desired_meta
                else:
                    report.local_modified.append(dst_key)
                    if not status_only:
                        err_stream.write(
                            f"CONFLICT (symlink): refusing to overwrite {dst_key} without --force\n"
                        )
                    if not status_only or show_diff:
                        diff_text = format_unified_diff(
                            local_bytes, entry.data, dst_key, entry.rel_src
                        )
                        if diff_text:
                            out_stream.write(diff_text)
                    if prev_info is not None:
                        new_files[dst_key] = prev_info
                continue

            if dst.is_dir():
                report.local_modified.append(dst_key)
                if not status_only:
                    err_stream.write(
                        f"CONFLICT (directory): destination {dst_key} is a directory; refusing to overwrite\n"
                    )
                if prev_info is not None:
                    new_files[dst_key] = prev_info
                continue

            local_bytes = dst.read_bytes()
            local_sha = sha256_bytes(local_bytes)
            local_mode = stat.S_IMODE(dst.lstat().st_mode)
            dir_mode_mismatch = (
                entry.dir_mode is not None
                and dst.parent != resolved_home
                and stat.S_IMODE(dst.parent.lstat().st_mode) != entry.dir_mode
            )

            if local_sha == entry.sha256:
                if local_mode == entry.mode and not dir_mode_mismatch:
                    report.unchanged.append(dst_key)
                else:
                    report.updated.append(dst_key)
                    if mutating:
                        atomic_write(dst, entry.data, entry.mode, entry.dir_mode, resolved_home)
                new_files[dst_key] = desired_meta
            elif prev_sha is not None and local_sha == prev_sha:
                report.updated.append(dst_key)
                if show_diff:
                    diff_text = format_unified_diff(local_bytes, entry.data, dst_key, entry.rel_src)
                    if diff_text:
                        out_stream.write(diff_text)
                if mutating:
                    atomic_write(dst, entry.data, entry.mode, entry.dir_mode, resolved_home)
                new_files[dst_key] = desired_meta
            else:
                if force:
                    report.forced.append(dst_key)
                    if show_diff:
                        diff_text = format_unified_diff(
                            local_bytes, entry.data, dst_key, entry.rel_src
                        )
                        if diff_text:
                            out_stream.write(diff_text)
                    if mutating:
                        bak = backup_existing_file(dst, resolved_home, resolved_state, backup_stamp)
                        report.backups.append((dst_key, str(bak)))
                        atomic_write(dst, entry.data, entry.mode, entry.dir_mode, resolved_home)
                    new_files[dst_key] = desired_meta
                else:
                    report.local_modified.append(dst_key)
                    if not status_only:
                        err_stream.write(
                            f"CONFLICT (local_modified): refusing to overwrite {dst_key} "
                            "(use --force to back up and overwrite)\n"
                        )
                    if not status_only or show_diff:
                        diff_text = format_unified_diff(
                            local_bytes, entry.data, dst_key, entry.rel_src
                        )
                        if diff_text:
                            out_stream.write(diff_text)
                    if prev_info is not None:
                        new_files[dst_key] = prev_info

        # Invariant 6: Safe orphan pruning
        active_keys = {str(e.dst_path) for e in entries}
        for dst_key, prev_info in sorted(prev_files.items()):
            if dst_key in active_keys:
                continue
            dst = Path(dst_key)
            prev_sha = prev_info.get("sha256") if isinstance(prev_info, dict) else None
            if not os.path.lexists(dst):
                report.pruned.append(dst_key)
                continue
            if dst.is_symlink() or dst.is_dir():
                report.orphan_preserved.append(dst_key)
                preserved = dict(prev_info)
                preserved["removed_upstream"] = True
                new_files[dst_key] = preserved
                if not status_only:
                    err_stream.write(
                        f"WARNING: upstream removed {dst_key}, preserving local non-regular entry\n"
                    )
                continue

            local_sha = sha256_bytes(dst.read_bytes())
            if prev_sha is not None and local_sha == prev_sha:
                report.pruned.append(dst_key)
                if mutating:
                    dst.unlink()
            else:
                report.orphan_preserved.append(dst_key)
                preserved = dict(prev_info)
                preserved["removed_upstream"] = True
                new_files[dst_key] = preserved
                if not status_only:
                    err_stream.write(
                        f"WARNING: upstream removed {dst_key}, preserving locally modified file\n"
                    )

        if mutating:
            write_manifest_atomic(
                manifest_path=manifest_path,
                source_id=source_id,
                source_root=source_root,
                snapshot_cl=snapshot_cl,
                target_os=target_os,
                files_map=new_files,
                home_dir=resolved_home,
            )

        if status_only:
            prev_updated = prev_manifest.get("updated_at", "<never>")
            prev_cl = prev_manifest.get("snapshot_cl", "")
            cl_part = f", snapshot_cl={prev_cl}" if prev_cl else ""
            out_stream.write(
                f"Status [{source_id}] (os={target_os}, last_sync={prev_updated}{cl_part}):\n"
            )
            for label, items in (
                ("created (pending)", report.created),
                ("updated (pending)", report.updated),
                ("local_modified", report.local_modified),
                ("pruned (pending)", report.pruned),
                ("orphan_preserved", report.orphan_preserved),
            ):
                for item in items:
                    out_stream.write(f"  {label}: {item}\n")
            out_stream.write(
                f"Summary [{source_id}]: unchanged={len(report.unchanged)} "
                f"created={len(report.created)} updated={len(report.updated)} "
                f"local_modified={len(report.local_modified)} pruned={len(report.pruned)} "
                f"orphan_preserved={len(report.orphan_preserved)}\n"
            )
        else:
            prefix = "[dry-run] " if dry_run else ""
            for label, items in (
                ("created", report.created),
                ("updated", report.updated),
                ("forced", report.forced),
                ("local_modified", report.local_modified),
                ("pruned", report.pruned),
                ("orphan_preserved", report.orphan_preserved),
            ):
                for item in items:
                    out_stream.write(f"{prefix}{label}: {item}\n")
            for orig, bak in report.backups:
                out_stream.write(f"{prefix}backup: {orig} -> {bak}\n")
            out_stream.write(
                f"{prefix}Summary [{source_id}] (os={target_os}): "
                f"unchanged={len(report.unchanged)} created={len(report.created)} "
                f"updated={len(report.updated)} forced={len(report.forced)} "
                f"local_modified={len(report.local_modified)} pruned={len(report.pruned)} "
                f"orphan_preserved={len(report.orphan_preserved)}\n"
            )

        return report

    if mutating:
        with acquire_lock(resolved_state / "sync.lock"):
            return _execute()
    return _execute()


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dotsync.py",
        description="Zero-dependency atomic dotfiles synchronization engine.",
    )
    parser.add_argument(
        "--source",
        required=True,
        help="Path to dotfiles source repository containing manifest-map.json.",
    )
    parser.add_argument(
        "--home",
        default=None,
        help="Target home directory (default: current user's ~).",
    )
    parser.add_argument(
        "--state-dir",
        default=None,
        help="State directory for manifests, lock, and backups (default: <home>/.local/state/dotfiles).",
    )
    parser.add_argument(
        "--os",
        dest="target_os",
        default=None,
        help="Override target OS ('linux' or 'darwin') for testing.",
    )
    parser.add_argument(
        "--snapshot-cl",
        default="",
        help="Optional upstream snapshot revision identifier recorded in the manifest.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show planned actions without modifying any files or manifests.",
    )
    parser.add_argument(
        "--diff",
        action="store_true",
        help="Print unified diffs for changed files.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Show offline sync status without modifying any files.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite locally modified files after creating timestamped backups.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    home_dir = Path(args.home).expanduser().resolve() if args.home else Path.home().resolve()
    state_dir = (
        Path(args.state_dir).expanduser().resolve()
        if args.state_dir
        else (home_dir / ".local" / "state" / "dotfiles")
    )
    target_os = (args.target_os or platform.system()).strip().lower()
    if target_os not in ("linux", "darwin"):
        sys.stderr.write(
            f"ERROR: Unsupported OS {target_os!r} (expected 'linux' or 'darwin')\n"
        )
        return 1

    try:
        report = run_sync(
            source_dir=Path(args.source),
            home_dir=home_dir,
            state_dir=state_dir,
            target_os=target_os,
            snapshot_cl=args.snapshot_cl,
            dry_run=args.dry_run,
            show_diff=args.diff,
            status_only=args.status,
            force=args.force,
        )
    except DotSyncError as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1

    if not args.status and report.has_conflicts:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
