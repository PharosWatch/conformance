"""Command line: lwd-conformance check HOST:PORT."""

from __future__ import annotations

import argparse
import json
import sys

import grpc

from . import __version__, service_pb2_grpc
from .checks import CHECKS, SAMPLE_DEPTHS, SEND_CHECK, passed, run_checks

SYMBOL = {"pass": "PASS", "fail": "FAIL", "warn": "WARN", "skip": "SKIP"}


def depths(text: str) -> tuple[int, ...]:
    values = tuple(int(part) for part in text.split(","))
    if any(v < 1 for v in values):
        raise argparse.ArgumentTypeError("depths must be 1 or more")
    return values


def check_one(address: str, args) -> dict:
    if args.plaintext:
        channel = grpc.insecure_channel(address)
    else:
        channel = grpc.secure_channel(address, grpc.ssl_channel_credentials())
    with channel:
        stub = service_pb2_grpc.CompactTxStreamerStub(channel)
        checks = [*CHECKS, SEND_CHECK] if args.send_test else CHECKS
        results = run_checks(stub, timeout=args.timeout, checks=checks, sample_depths=args.samples)
    return {"address": address, "passed": passed(results), "results": [r.__dict__ for r in results]}


def print_table(report: dict) -> None:
    results = report["results"]
    for r in results:
        print(f"{SYMBOL[r['status']]}  {r['id']:<14} {r['title']}\n      {r['detail']}")
        if r["not_checked"]:
            print(f"      not checked: {', '.join(r['not_checked'])}")
    good = sum(r["status"] == "pass" for r in results)
    print(f"\n{'PASSED' if report['passed'] else 'FAILED'}: {good}/{len(results)} checks passed")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="lwd-conformance", description=__doc__)
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="run the checks against one or more servers")
    c.add_argument("addresses", nargs="+", metavar="address", help="host:port of a light-wallet server")
    c.add_argument("--plaintext", action="store_true", help="use an unencrypted connection (local servers)")
    c.add_argument("--timeout", type=float, default=10.0, help="seconds per call")
    c.add_argument("--samples", type=depths, default=SAMPLE_DEPTHS, help="block depths to sample, e.g. 10,1000")
    c.add_argument("--json", action="store_true", help="print JSON; a list when several servers are given")
    c.add_argument(
        "--send-test",
        action="store_true",
        help="also submit invalid bytes with SendTransaction; skipped on mainnet",
    )
    args = ap.parse_args(argv)

    reports = []
    for address in args.addresses:
        reports.append(check_one(address, args))
        if not args.json:
            if len(args.addresses) > 1:
                print(f"== {address}")
            print_table(reports[-1])
    if args.json:
        print(json.dumps(reports[0] if len(reports) == 1 else reports, indent=2))
    return 0 if all(r["passed"] for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
