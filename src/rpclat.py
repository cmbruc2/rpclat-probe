"""Probe JSON-RPC endpoints for latency and block freshness.

Network access is isolated in :func:`rpc_call`, so parsing, statistics,
reporting and storage stay testable without a live node.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_SAMPLES = 5
DEFAULT_TIMEOUT = 5.0
CHAIN_METHOD = "eth_chainId"
BLOCK_METHOD = "eth_blockNumber"
HEAD_METHOD = "eth_getBlockByNumber"

HEADER = (
    f"{'endpoint':<18} {'ok':<3} {'median':>8} {'min':>8} "
    f"{'max':>8} {'block':>10} {'age_s':>7}"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    ok INTEGER NOT NULL,
    median_ms REAL,
    block_number INTEGER,
    block_age_s REAL,
    error TEXT
);
"""


class RpcError(Exception):
    """Raised when an endpoint replies with a JSON-RPC error object."""


@dataclass
class Endpoint:
    """A named JSON-RPC URL taken from the endpoints file."""

    name: str
    url: str


@dataclass
class ProbeResult:
    """Everything one endpoint reported during a single probe."""

    name: str
    url: str
    ok: bool = False
    chain_id: int | None = None
    block_number: int | None = None
    block_age_s: float | None = None
    latencies_ms: list[float] = field(default_factory=list)
    error: str | None = None

    @property
    def median_ms(self) -> float | None:
        return statistics.median(self.latencies_ms) if self.latencies_ms else None

    @property
    def min_ms(self) -> float | None:
        return min(self.latencies_ms) if self.latencies_ms else None

    @property
    def max_ms(self) -> float | None:
        return max(self.latencies_ms) if self.latencies_ms else None


def parse_endpoints(text: str) -> list[Endpoint]:
    """Turn the endpoints file body into a list of unique endpoints."""
    endpoints: list[Endpoint] = []
    seen: set[str] = set()
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) == 1:
            name, url = parts[0], parts[0]
        elif len(parts) == 2:
            name, url = parts
        else:
            raise ValueError(f"line {lineno}: expected '<name> <url>' or '<url>'")
        if name in seen:
            raise ValueError(f"line {lineno}: duplicate endpoint name {name!r}")
        seen.add(name)
        endpoints.append(Endpoint(name=name, url=url))
    return endpoints


def load_endpoints(path: Path) -> list[Endpoint]:
    """Read an endpoints file from disk."""
    return parse_endpoints(path.read_text(encoding="utf-8"))


def rpc_call(
    url: str,
    method: str,
    params: list,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    request_id: int = 1,
) -> tuple[object, float]:
    """Send one JSON-RPC request and return its result plus elapsed milliseconds."""
    payload = json.dumps(
        {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
    ).encode("utf-8")
    request = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json"}
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read()
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    envelope = json.loads(body)
    if envelope.get("error"):
        raise RpcError(envelope["error"].get("message", "unknown error"))
    return envelope.get("result"), elapsed_ms


def probe_endpoint(
    endpoint: Endpoint,
    samples: int,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    clock=time.time,
) -> ProbeResult:
    """Run the sample loop against one endpoint, never raising on failure."""
    result = ProbeResult(name=endpoint.name, url=endpoint.url)
    try:
        chain_raw, _ = rpc_call(endpoint.url, CHAIN_METHOD, [], timeout=timeout)
        result.chain_id = int(chain_raw, 16)
        for index in range(samples):
            block_raw, elapsed_ms = rpc_call(
                endpoint.url,
                BLOCK_METHOD,
                [],
                timeout=timeout,
                request_id=index + 2,
            )
            result.block_number = int(block_raw, 16)
            result.latencies_ms.append(round(elapsed_ms, 3))
        head, _ = rpc_call(
            endpoint.url,
            HEAD_METHOD,
            ["latest", False],
            timeout=timeout,
            request_id=samples + 2,
        )
        if head and head.get("timestamp"):
            head_time = int(head["timestamp"], 16)
            result.block_age_s = round(max(clock() - head_time, 0.0), 1)
        result.ok = True
    except (urllib.error.URLError, RpcError, OSError, TypeError, ValueError) as exc:
        result.error = str(exc) or exc.__class__.__name__
        result.ok = False
    return result


def format_ms(value: float | None) -> str:
    """Render a latency value for the text table."""
    return "-" if value is None else f"{value:.1f}"


def format_table(results: list[ProbeResult]) -> str:
    """Build the aligned latency table."""
    lines = [HEADER, "-" * len(HEADER)]
    for result in results:
        block = "-" if result.block_number is None else str(result.block_number)
        age = "-" if result.block_age_s is None else f"{result.block_age_s:.1f}"
        lines.append(
            f"{result.name[:18]:<18} {'yes' if result.ok else 'no':<3} "
            f"{format_ms(result.median_ms):>8} {format_ms(result.min_ms):>8} "
            f"{format_ms(result.max_ms):>8} {block:>10} {age:>7}"
        )
    return "\n".join(lines)


def format_report(results: list[ProbeResult]) -> str:
    """Table plus a short failure list when any endpoint is unreachable."""
    report = format_table(results)
    problems = [f"{r.name}: {r.error}" for r in results if not r.ok]
    if not problems:
        return report
    return report + "\n\nfailures:\n" + "\n".join(f"  {item}" for item in problems)


def result_to_dict(result: ProbeResult) -> dict:
    """Flatten one probe result into a JSON-friendly mapping."""
    return {
        "name": result.name,
        "url": result.url,
        "ok": result.ok,
        "chain_id": result.chain_id,
        "block_number": result.block_number,
        "block_age_s": result.block_age_s,
        "latencies_ms": result.latencies_ms,
        "median_ms": result.median_ms,
        "min_ms": result.min_ms,
        "max_ms": result.max_ms,
        "error": result.error,
    }


def open_history(path: Path) -> sqlite3.Connection:
    """Open (and create if needed) the sqlite history database."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.executescript(SCHEMA)
    return connection


def save_run(
    connection: sqlite3.Connection,
    results: list[ProbeResult],
    created_at: str | None = None,
) -> int:
    """Append one row per endpoint and return how many rows were written."""
    stamp = created_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = [
        (
            stamp,
            result.name,
            int(result.ok),
            result.median_ms,
            result.block_number,
            result.block_age_s,
            result.error,
        )
        for result in results
    ]
    with connection:
        connection.executemany(
            "INSERT INTO runs"
            " (created_at, endpoint, ok, median_ms, block_number, block_age_s, error)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
    return len(rows)


def recent_runs(connection: sqlite3.Connection, limit: int = 10) -> list[tuple]:
    """Return the newest history rows, most recent first."""
    cursor = connection.execute(
        "SELECT created_at, endpoint, ok, median_ms FROM runs ORDER BY id DESC LIMIT ?",
        (limit,),
    )
    return cursor.fetchall()


def build_parser() -> argparse.ArgumentParser:
    """Describe the command line interface."""
    parser = argparse.ArgumentParser(
        prog="rpclat",
        description="Measure JSON-RPC latency and block freshness across endpoints.",
    )
    parser.add_argument(
        "endpoints", type=Path, help="file with one '<name> <url>' per line"
    )
    parser.add_argument(
        "--samples",
        type=int,
        default=DEFAULT_SAMPLES,
        help=f"block number calls per endpoint (default: {DEFAULT_SAMPLES})",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"per-request timeout in seconds (default: {DEFAULT_TIMEOUT})",
    )
    parser.add_argument("--json", action="store_true", help="print results as JSON")
    parser.add_argument("--db", type=Path, help="sqlite file used to keep a run history")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns the process exit code."""
    args = build_parser().parse_args(argv)
    if args.samples < 1:
        print("rpclat: --samples must be at least 1", file=sys.stderr)
        return 2
    try:
        endpoints = load_endpoints(args.endpoints)
    except (OSError, ValueError) as exc:
        print(f"rpclat: {exc}", file=sys.stderr)
        return 2
    if not endpoints:
        print("rpclat: endpoints file is empty", file=sys.stderr)
        return 2
    results = [
        probe_endpoint(endpoint, args.samples, timeout=args.timeout)
        for endpoint in endpoints
    ]
    if args.json:
        print(json.dumps([result_to_dict(result) for result in results], indent=2))
    else:
        print(format_report(results))
    if args.db:
        connection = open_history(args.db)
        try:
            save_run(connection, results)
        finally:
            connection.close()
    return 0 if all(result.ok for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
