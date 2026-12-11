"""Remove superseded Players snapshots and local staging data after fourteen days."""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .repository import Repository


def clean_player_history(root: Path, repository: Repository, *, dry_run: bool = False) -> dict:
    today = datetime.now(timezone.utc)
    cutoff = today - timedelta(days=14)
    cutoff_iso = cutoff.isoformat(timespec="seconds")
    kept_batches, kept_runs, kept_executions = set(), set(), set()
    counts = {}
    with repository.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TEMP TABLE old_jobs AS SELECT id,plan_id FROM executions e "
                   "WHERE updated_at<? AND status IN ('completed_readback','failed','stopped') "
                   "AND NOT EXISTS(SELECT 1 FROM active_scope s WHERE s.execution_id=e.id) "
                   "AND NOT EXISTS(SELECT 1 FROM execution_items i WHERE i.execution_id=e.id AND i.status='unknown')",
                   (cutoff_iso,))
        db.execute("CREATE TEMP TABLE old_plans AS SELECT id FROM plans WHERE "
                   "(execution_id IS NULL AND expires_at<?) OR id IN (SELECT plan_id FROM old_jobs)", (cutoff_iso,))
        db.execute("CREATE TEMP TABLE keep_collection(id TEXT PRIMARY KEY)")
        db.execute("CREATE TEMP TABLE keep_snapshot(id TEXT PRIMARY KEY)")
        for row in db.execute("SELECT id,execution_id,payload_json FROM plans WHERE id NOT IN (SELECT id FROM old_plans)"):
            plan = json.loads(row["payload_json"])
            if row["execution_id"]:
                kept_executions.add(row["execution_id"])
            if plan.get("batch_id"):
                kept_batches.add(plan["batch_id"])
            for key in ("artifact_path", "context_artifact_path"):
                if plan.get(key):
                    kept_runs.add(Path(plan[key]).parent.name)
            if plan.get("collection_id"):
                db.execute("INSERT OR IGNORE INTO keep_collection VALUES (?)", (plan["collection_id"],))
            if plan.get("snapshot_id"):
                db.execute("INSERT OR IGNORE INTO keep_snapshot VALUES (?)", (plan["snapshot_id"],))
        db.execute("INSERT OR IGNORE INTO keep_snapshot SELECT id FROM model_snapshots WHERE rowid IN "
                   "(SELECT MAX(rowid) FROM model_snapshots GROUP BY owner)")
        db.execute("INSERT OR IGNORE INTO keep_collection SELECT id FROM collections WHERE status IN "
                   "('success','success_no_candidates') ORDER BY rowid DESC LIMIT 1")
        db.execute("CREATE TEMP TABLE old_collections AS SELECT id FROM collections WHERE created_at<? "
                   "AND id NOT IN (SELECT id FROM keep_collection)", (cutoff_iso,))
        db.execute("CREATE TEMP TABLE old_snapshots AS SELECT id FROM model_snapshots WHERE created_at<? "
                   "AND id NOT IN (SELECT id FROM keep_snapshot)", (cutoff_iso,))
        for table, column, ids in (
            ("dynamic_update_receipts", "execution_id", "old_jobs"), ("execution_items", "execution_id", "old_jobs"),
            ("events", "execution_id", "old_jobs"), ("executions", "id", "old_jobs"), ("plans", "id", "old_plans"),
            ("candidate_rows_v2", "collection_id", "old_collections"), ("candidates", "collection_id", "old_collections"),
            ("collection_meta", "collection_id", "old_collections"), ("collections", "id", "old_collections"),
            ("model_snapshot_rows", "snapshot_id", "old_snapshots"), ("model_snapshots", "id", "old_snapshots"),
        ):
            where = f"FROM {table} WHERE {column} IN (SELECT id FROM {ids})"
            counts[table] = db.execute("SELECT COUNT(*) " + where).fetchone()[0]
            if not dry_run:
                db.execute("DELETE " + where)
        if not dry_run:
            db.execute("DELETE FROM dynamic_update_receipts WHERE execution_id IS NULL AND completed_at<?", (cutoff_iso,))
        db.commit()
        free = db.execute("PRAGMA freelist_count").fetchone()[0]
        pages = db.execute("PRAGMA page_count").fetchone()[0]
        if not dry_run and free > 0.2 * pages and free * db.execute("PRAGMA page_size").fetchone()[0] > 10 * 1024**2:
            db.execute("VACUUM")

    files = size = 0
    for name, keep in (("image_batches", kept_batches), ("runs", kept_runs), ("dynamic_updates", kept_executions)):
        parent = root / name
        if not parent.is_dir() or parent.is_symlink():
            continue
        for folder in parent.iterdir():
            if (not re.fullmatch(r"[0-9a-f]{32}", folder.name) or folder.name in keep
                    or folder.is_symlink() or not folder.is_dir()
                    or folder.stat().st_mtime >= cutoff.timestamp()):
                continue
            entries = list(folder.rglob("*"))
            if any(p.is_symlink() or p.stat().st_mtime >= cutoff.timestamp() for p in entries):
                continue
            lengths = [p.stat().st_size for p in entries if p.is_file()]
            if not dry_run:
                shutil.rmtree(folder)
            files += len(lengths)
            size += sum(lengths)
    return {"dry_run": dry_run, "days": 14, "files": files, "bytes": size, "rows": counts}
