from __future__ import annotations

import argparse
import json
import sqlite3
import sys

from .collection import collect_only
from .dynamic_update_service import recover_rejected_update, run_scheduled_dynamic_update
from .repository import Repository
from .settings import Settings
from .shared_session import shared_client


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FC27 Players 云端维护 CLI")
    parser.add_argument("command", choices=(
        "init-db", "migrate-feature-parity", "collect-only", "status",
        "import-legacy-blocks", "run-dynamic-updates", "recover-dynamic-update", "clean-player-history",
    ))
    parser.add_argument("--days-new", type=int, choices=(1, 3, 7, 14, 30))
    parser.add_argument("--dry-run", action="store_true", help="仅检查动态球员变更并保存回执，不写后台")
    parser.add_argument("--trigger", choices=("scheduled", "manual"), default="scheduled")
    parser.add_argument("--receipt-id")
    parser.add_argument("--uploaded-only", action="store_true", help="只恢复已上传附件，其余球员等待完整卡图")
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    repository = Repository(settings.data_root / "db" / "control.sqlite3")
    if args.command == "init-db":
        repository.initialize()
        print("state_db_initialized")
    elif args.command == "migrate-feature-parity":
        repository.migrate_feature_parity()
        print("feature_parity_schema_2_migrated")
    elif args.command == "collect-only":
        print(json.dumps(collect_only(settings, repository, days_new=args.days_new), ensure_ascii=False))
    elif args.command == "import-legacy-blocks":
        source = settings.data_root / "imports" / "legacy_unresolved.json"
        records = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            raise ValueError("旧端未决清单必须是数组")
        print(json.dumps({"legacy_unresolved_ids": repository.import_legacy_blocks(records)}, ensure_ascii=False))
    elif args.command == "recover-dynamic-update":
        if not settings.shared_backend_session or not args.receipt_id:
            raise ValueError("SHARED_SESSION_AND_ORIGINAL_RECEIPT_REQUIRED")
        result = recover_rejected_update(settings, repository, shared_client(settings), args.receipt_id, dry_run=args.dry_run, uploaded_only=args.uploaded_only)
        print(json.dumps({k: v for k, v in result.items() if k not in {"items", "actor"}}, ensure_ascii=False))
    elif args.command == "clean-player-history":
        from .retention import clean_player_history
        print(json.dumps(clean_player_history(settings.data_root, repository, dry_run=args.dry_run)))
    elif args.command == "run-dynamic-updates":
        if not settings.shared_backend_session:
            raise ValueError("FS_SHARED_BACKEND_SESSION_REQUIRED")
        if args.trigger == "scheduled" and not args.dry_run:
            from .retention import clean_player_history
            try:
                print(json.dumps({"retention": clean_player_history(settings.data_root, repository)}), flush=True)
            except (OSError, sqlite3.Error, ValueError) as exc:
                print(f"Player history cleanup failed: {exc}", file=sys.stderr)
        client = shared_client(settings)
        receipt = run_scheduled_dynamic_update(
            settings, repository, client,
            actor="cli-" + args.trigger,
            trigger=args.trigger,
            dry_run=args.dry_run,
        )
        print(json.dumps({
            "receipt_id": receipt["id"],
            "status": receipt["status"],
            "summary": receipt["summary"],
        }, ensure_ascii=False))
    else:
        print(json.dumps({"latest": repository.latest_collection(),
                          "latest_success": repository.last_successful_collection(),
                          "jobs": repository.status_counts(),
                          "write_enabled": settings.write_enabled}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
