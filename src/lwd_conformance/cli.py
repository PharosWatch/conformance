"""Command line: lwd-conformance check HOST:PORT."""

from __future__ import annotations

import argparse
import json
import sys

import grpc

from . import __version__, service_pb2_grpc
from .checks import passed, run_checks

SYMBOL = {"pass": "PASS", "fail": "FAIL", "warn": "WARN", "skip": "SKIP"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="lwd-conformance", description=__doc__)
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="run the read-only checks against one server")
    c.add_argument("address", help="host:port of a light-wallet server")
    c.add_argument("--plaintext", action="store_true", help="use an unencrypted connection (local servers)")
    c.add_argument("--timeout", type=float, default=10.0, help="seconds per call")
    c.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = ap.parse_args(argv)

    if args.plaintext:
        channel = grpc.insecure_channel(args.address)
    else:
        channel = grpc.secure_channel(args.address, grpc.ssl_channel_credentials())
    with channel:
        results = run_checks(service_pb2_grpc.CompactTxStreamerStub(channel), timeout=args.timeout)

    ok = passed(results)
    if args.json:
        print(json.dumps({"address": args.address, "passed": ok, "results": [r.__dict__ for r in results]}, indent=2))
    else:
        for r in results:
            print(f"{SYMBOL[r.status]}  {r.id:<14} {r.title}\n      {r.detail}")
        print(
            f"\n{'PASSED' if ok else 'FAILED'}: {sum(r.status == 'pass' for r in results)}/{len(results)} checks passed"
        )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
