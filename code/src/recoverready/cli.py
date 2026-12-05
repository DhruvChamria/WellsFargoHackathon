"""Operator tools for synthetic fixture generation, evidence and local backup proofs."""

from argparse import ArgumentParser
from datetime import UTC, datetime
from time import monotonic, sleep
from uuid import UUID
import json
import sqlite3
import sys

from .backup import BackupError, Restic
from .catalog import instant, load_catalog, utc
from .fixtures import (
    FIXTURES, PRESETS, SEED, FixtureError, build_fixtures, cleanup_fixtures, prepare_state, read_sealed, under,
)
from .protection import protection_status, run_due
from .replay_catalogs import REPLAY_SEED, export_replay_packs
from .store import Store


def configure() -> ArgumentParser:
    parser = ArgumentParser(prog="python -m recoverready.cli")
    sub = parser.add_subparsers(dest="operation", required=True)
    for action in ("fixtures", "cleanup"):
        command = sub.add_parser(action)
        command.add_argument("--preset", required=True, choices=PRESETS)
        command.add_argument("--seed", type=int, default=SEED)
    replay = sub.add_parser("catalog-fixtures", help="Export the two reproducible planner catalogs")
    replay.add_argument("--seed", type=int, default=REPLAY_SEED)
    backup = sub.add_parser("backup")
    backup.add_argument("--tier", required=True, choices=("gold", "silver"))
    backup.add_argument("--fixture", required=True, choices=FIXTURES)
    backup.add_argument("--version", required=True, type=int, choices=(1, 2))
    protection = sub.add_parser("protection", help="Run due Gold and Silver fixture backups")
    mode = protection.add_mutually_exclusive_group()
    mode.add_argument("--watch", action="store_true", help="Check for new protection windows every 30 seconds")
    mode.add_argument("--status", action="store_true", help="Show recent backups and retention status")
    protection.add_argument("--at", type=instant, help="Evaluate one window at an explicit ISO 8601 time")
    evidence = sub.add_parser("evidence")
    evidence.add_argument("--exercise", type=UUID, required=True)
    return parser


def main() -> int:
    parser = configure()
    args = parser.parse_args()
    if args.operation == "protection" and args.watch and args.at is not None:
        parser.error("--at is only available for a single tick or status query")
    try:
        state = prepare_state()
        if args.operation == "fixtures":
            start = monotonic()
            result = build_fixtures(state, args.preset, args.seed)
            result = {**result, "elapsed_s": round(monotonic() - start, 6)}
        elif args.operation == "cleanup":
            result = {"preset": args.preset, "removed": cleanup_fixtures(state, args.preset, args.seed)}
        elif args.operation == "catalog-fixtures":
            result = export_replay_packs(state, args.seed)
        else:
            catalog = load_catalog()
            store = Store(under(state, state / "recoverready.sqlite3"))
            store.initialize(catalog.version)
            if args.operation == "backup":
                tier = "silver" if args.fixture == "linux" else "gold"
                if args.tier != tier:
                    raise FixtureError("This workload does not belong to the selected tier.")
                work = next(item for item in catalog.workloads.values() if item.fixture == args.fixture)
                point = next(
                    item for item in catalog.points_by_workload[work.id] if item.fixture_version == args.version
                )
                build_fixtures(state, "tiny")
                artifact = read_sealed(state, "tiny", SEED, args.fixture, args.version)
                result = Restic(state).snapshot(artifact, tier.title(), utc(point.created))
                result["operation"] = "on-demand backup"
                store.record_backup(
                    args.fixture, args.version, result["snapshot_id"], tier.title(), utc(point.created), artifact.digest,
                )
            elif args.operation == "protection":
                if args.status:
                    result = protection_status(store, args.at or datetime.now(UTC))
                else:
                    adapter = Restic(state)
                    result = run_due(catalog, store, adapter, args.at or datetime.now(UTC))
                    if args.watch:
                        print(json.dumps(result, ensure_ascii=True), flush=True)
                        while True:
                            sleep(30)
                            result = run_due(catalog, store, adapter, datetime.now(UTC))
                            if any(window["action"] != "already-recorded" for window in result["windows"]):
                                print(json.dumps(result, ensure_ascii=True), flush=True)
            else:
                exercise = store.exercise(str(args.exercise))
                if exercise is None or exercise["evidence_json"] is None:
                    raise FixtureError("The requested evidence is unavailable.")
                result = json.loads(exercise["evidence_json"])
    except KeyboardInterrupt:
        return 0
    except (FixtureError, BackupError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error, ValueError):
        print("Could not complete the operation with the local catalog or state.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=True))
    return int(any(window["action"] == "failed" for window in result.get("windows", [])))


if __name__ == "__main__":
    raise SystemExit(main())
