"""``toldyou`` command-line entry point (layer 8)."""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from toldyou_brain import __version__
from toldyou_brain.config import ProfileError, fingerprint, load_profile


def _cmd_version(_: argparse.Namespace) -> int:
    print(__version__)
    return 0


def _cmd_profile_validate(args: argparse.Namespace) -> int:
    failed = False
    for path in args.paths:
        try:
            profile = load_profile(path)
        except ProfileError as exc:
            print(f"FAIL {exc}", file=sys.stderr)
            failed = True
            continue
        meta = profile.profile
        print(f"OK   {path} ({meta.name} {meta.version}, {meta.status}) {fingerprint(profile)}")
    return 1 if failed else 0


def _cmd_profile_show(args: argparse.Namespace) -> int:
    try:
        profile = load_profile(args.path)
    except ProfileError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    document = {"fingerprint": fingerprint(profile), **profile.model_dump(mode="json")}
    print(json.dumps(document, indent=2))
    return 0


def _cmd_profile_fingerprint(args: argparse.Namespace) -> int:
    try:
        profile = load_profile(args.path)
    except ProfileError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    print(fingerprint(profile))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="toldyou", description="ToldYou-Brain command line.")
    commands = parser.add_subparsers(dest="command", required=True)

    version = commands.add_parser("version", help="print the package version")
    version.set_defaults(handler=_cmd_version)

    profile = commands.add_parser("profile", help="work with strategy profiles")
    profile_commands = profile.add_subparsers(dest="profile_command", required=True)

    validate = profile_commands.add_parser("validate", help="validate one or more profiles")
    validate.add_argument("paths", nargs="+", type=Path)
    validate.set_defaults(handler=_cmd_profile_validate)

    show = profile_commands.add_parser("show", help="print a parsed profile as JSON")
    show.add_argument("path", type=Path)
    show.set_defaults(handler=_cmd_profile_show)

    fp = profile_commands.add_parser("fingerprint", help="print a profile's fingerprint")
    fp.add_argument("path", type=Path)
    fp.set_defaults(handler=_cmd_profile_fingerprint)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result: int = args.handler(args)
    return result


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
