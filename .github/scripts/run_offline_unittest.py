#!/usr/bin/env python3
"""Run the repository's offline unit suites with outbound networking disabled.

The shared five-operator harness and its read-only adapters are offline-only by
design.  This runner enforces that property during the test run instead of
relying on review alone: outbound socket connections and name resolution raise
immediately, so an accidental cloud, SSH, Kube API, libvirt, or HTTP dependency
fails the job instead of silently reaching for the network.

Suites are selected either by explicit module names or by unittest discovery
patterns.  Test identities are the plain unittest names
(``module.Class.test_method``), so CI job and artifact names stay stable.
"""
from __future__ import annotations

import argparse
import json
import socket
import subprocess
import os
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SUITE_DIR = REPO_ROOT / "lab"


def _refuse_network(*_args, **_kwargs):
    raise RuntimeError(
        "offline CI run blocked a network operation; "
        "shared-operator suites must stay offline"
    )


def _refuse_subprocess(*_a, **_k):
    raise RuntimeError("offline CI run blocked a subprocess operation; shared-operator suites must stay offline")


def disable_network() -> None:
    """Make every outbound connection, lookup, and subprocess fail loudly."""

    socket.getaddrinfo = _refuse_network
    socket.gethostbyname = _refuse_network
    socket.gethostbyname_ex = _refuse_network
    socket.create_connection = _refuse_network
    socket.socket.connect = _refuse_network
    socket.socket.connect_ex = _refuse_network
    # Any live operator or collector must not spawn cluster tooling during offline CI.
    subprocess.Popen = _refuse_subprocess  # type: ignore
    subprocess.run = _refuse_subprocess  # type: ignore
    subprocess.call = _refuse_subprocess  # type: ignore
    subprocess.check_call = _refuse_subprocess  # type: ignore
    subprocess.check_output = _refuse_subprocess  # type: ignore
    os.system = _refuse_subprocess  # type: ignore
    os.popen = _refuse_subprocess  # type: ignore


def _discover(suite_dir: Path, patterns: list[str]) -> unittest.TestSuite:
    """Discover tests once per unique test id.

    Patterns are allowed to overlap (for example ``test_shared_operator_*.py``
    and ``test_*live_collector*.py`` both match the live-collector suite).
    Adding the same test twice would inflate counts and silently rerun tests,
    so deduplicate by the stable unittest id and keep a deterministic order.
    """

    loader = unittest.TestLoader()
    discovered: dict[str, unittest.TestCase] = {}
    for pattern in patterns:
        for test in _iter_tests(
            loader.discover(
                start_dir=str(suite_dir),
                pattern=pattern,
                top_level_dir=str(suite_dir),
            )
        ):
            discovered.setdefault(test.id(), test)
    return unittest.TestSuite(discovered[test_id] for test_id in sorted(discovered))


def _iter_tests(suite: unittest.TestSuite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from _iter_tests(test)
        else:
            yield test


def _test_ids(suite: unittest.TestSuite) -> list[str]:
    return sorted(test.id() for test in _iter_tests(suite))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "modules",
        nargs="*",
        help="explicit test module names, e.g. test_shared_operator_contract",
    )
    parser.add_argument(
        "--pattern",
        action="append",
        default=[],
        help="unittest discovery pattern such as 'test_shared_operator_*.py'; repeatable",
    )
    parser.add_argument(
        "--require-module",
        action="append",
        default=[],
        help="module that discovery must contain; repeatable",
    )
    parser.add_argument(
        "--suite-dir",
        type=Path,
        default=DEFAULT_SUITE_DIR,
        help="directory prepended to sys.path (default: <repo>/lab)",
    )
    parser.add_argument(
        "--min-tests",
        type=int,
        default=0,
        help="fail if fewer than this many unique tests are discovered",
    )
    parser.add_argument(
        "--summary-json",
        type=Path,
        default=None,
        help="optional path for a deterministic JSON run summary",
    )
    parser.add_argument(
        "--no-failfast",
        dest="failfast",
        action="store_false",
        help="continue after the first failing test (default: stop immediately)",
    )
    args = parser.parse_args(argv)

    if not args.modules and not args.pattern:
        parser.error("give at least one test module or --pattern")

    suite_dir = args.suite_dir.resolve()
    if not suite_dir.is_dir():
        parser.error(f"suite directory not found: {suite_dir}")
    sys.path.insert(0, str(suite_dir))

    disable_network()
    print(f"offline network guard active; suite dir: {suite_dir}", flush=True)

    if args.pattern:
        suite = _discover(suite_dir, args.pattern)
        ids = _test_ids(suite)
        if not ids:
            raise SystemExit(f"no tests discovered by patterns {args.pattern}")
        if len(ids) < args.min_tests:
            raise SystemExit(
                f"discovered {len(ids)} unique tests but --min-tests is "
                f"{args.min_tests}; test selection shrank unexpectedly"
            )
        for module in args.require_module:
            if not any(test_id.startswith(f"{module}.") for test_id in ids):
                raise SystemExit(
                    f"required module {module} was not discovered by "
                    f"patterns {args.pattern}"
                )
        print(f"discovered {len(ids)} tests:", flush=True)
        for test_id in ids:
            print(f"  {test_id}", flush=True)
    else:
        suite = unittest.TestLoader().loadTestsFromNames(args.modules)
        ids = _test_ids(suite)
        if len(ids) < args.min_tests:
            raise SystemExit(
                f"loaded {len(ids)} tests but --min-tests is {args.min_tests}"
            )

    result = unittest.TextTestRunner(
        verbosity=2, failfast=args.failfast
    ).run(suite)
    failed = [test.id() for test, _ in result.failures + result.errors]
    print(
        f"offline run summary: tests={result.testsRun} "
        f"failures={len(result.failures)} errors={len(result.errors)} "
        f"skipped={len(result.skipped)} failfast={args.failfast}",
        flush=True,
    )

    if args.summary_json is not None:
        summary = {
            "offline_only": True,
            "failfast": bool(args.failfast),
            "patterns": args.pattern,
            "discovered": len(ids),
            "tests": result.testsRun,
            "test_ids": ids,
            "failures": len(result.failures),
            "errors": len(result.errors),
            "skipped": len(result.skipped),
            "failed_tests": sorted(failed),
            "not_run_after_failfast": max(len(ids) - result.testsRun, 0),
            "successful": result.wasSuccessful(),
        }
        args.summary_json.parent.mkdir(parents=True, exist_ok=True)
        args.summary_json.write_text(
            json.dumps(summary, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
