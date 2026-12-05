"""python -m recoverready.datagen generate --seed N --out DIR --profile {demo,small,medium}
python -m recoverready.datagen verify --out DIR
"""

from argparse import ArgumentParser
from pathlib import Path
import sys

from .generate import build_dataset
from .manifest import VerifyError, verify_dataset, write_manifest
from .shapes import PROFILES
from .write import write_zip


def configure() -> ArgumentParser:
    parser = ArgumentParser(prog="python -m recoverready.datagen")
    sub = parser.add_subparsers(dest="operation", required=True)
    generate = sub.add_parser("generate", help="Write dataset.zip and manifest.json to --out")
    generate.add_argument("--seed", type=int, required=True)
    generate.add_argument("--out", type=Path, required=True)
    generate.add_argument("--profile", choices=sorted(PROFILES), default="small")
    verify = sub.add_parser("verify", help="Recompute hashes/row counts and cross-file IDs")
    verify.add_argument("--out", type=Path, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = configure().parse_args(argv)
    if args.operation == "generate":
        args.out.mkdir(parents=True, exist_ok=True)
        dataset = build_dataset(args.seed, args.profile)
        write_zip(dataset, args.out / "dataset.zip")
        manifest = write_manifest(dataset, args.out / "dataset.zip", args.out / "manifest.json")
        print(f"wrote {args.out / 'dataset.zip'} and manifest.json ({len(manifest['files'])} files)")
        return 0
    try:
        manifest = verify_dataset(args.out)
    except VerifyError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"OK: seed={manifest['seed']} profile={manifest['profile']} files={len(manifest['files'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
