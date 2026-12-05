"""Rewrite already-published daily files so they follow the current masking rules.

Files exported by older versions could carry raw request paths of the listener channel (the
`target` column of events-<day>.jsonl / .parquet and the keys of `listener_probes_by_path` in
summary*.json). This script replaces them with the normalised routes the exporter now publishes
(observatory/core/pathmask.public_route) and leaves every other value as it is.

    python scripts/remask_public_exports.py --dir /srv/public            # dry run: list what would change
    python scripts/remask_public_exports.py --dir /srv/public --apply    # rewrite the files

Each file is written to a temporary file in the same folder and then moved over the original
(atomic on one file system); file permissions are kept. Parquet files need pyarrow or duckdb; when
neither is installed they are skipped with a warning (the .jsonl copy is still cleaned). The script
prints file names and counts only, never the values it replaces. It makes no network calls.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from observatory.core.pathmask import public_route  # noqa: E402

EVENTS = re.compile(r"^events-\d{4}-\d{2}-\d{2}\.(jsonl|parquet)$")
SUMMARY = re.compile(r"^summary(-\d{4}-\d{2}-\d{2})?\.json$")


def _atomic_write(target: Path, write: Callable[[Path], None]) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        write(tmp)
        with open(tmp, "rb") as fh:
            os.fsync(fh.fileno())
        os.chmod(tmp, stat.S_IMODE(target.stat().st_mode))
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            tmp.unlink()


def _remask_row(row: dict) -> bool:
    if isinstance(row, dict) and row.get("channel") == "listener":
        new = public_route(row.get("target"))
        if new != row.get("target"):
            row["target"] = new
            return True
    return False


def remask_summary(data: dict) -> int:
    """Re-key listener_probes_by_path by normalised route; returns the number of keys changed."""
    probes = data.get("listener_probes_by_path") if isinstance(data, dict) else None
    if not isinstance(probes, dict):
        return 0
    merged: Counter = Counter()
    changed = 0
    for key, count in probes.items():
        new = key if key == "other" else public_route(None if key in (None, "null") else key)
        changed += new != key
        merged[new] += count
    if changed:
        data["listener_probes_by_path"] = dict(sorted(merged.items(), key=lambda kv: -kv[1]))
    return changed


def _jsonl(path: Path, apply: bool) -> int:
    lines = path.read_text(encoding="utf-8").splitlines()
    out, changed = [], 0
    for line in lines:
        if not line.strip():
            continue
        row = json.loads(line)
        changed += _remask_row(row)
        out.append(json.dumps(row))
    if changed and apply:
        _atomic_write(path, lambda tmp: tmp.write_text("".join(r + "\n" for r in out), encoding="utf-8"))
    return changed


def _summary(path: Path, apply: bool) -> int:
    data = json.loads(path.read_text(encoding="utf-8"))
    changed = remask_summary(data)
    if changed and apply:
        _atomic_write(path, lambda tmp: tmp.write_text(json.dumps(data, indent=2), encoding="utf-8"))
    return changed


def _sql_str(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def _parquet(path: Path, apply: bool) -> int | None:
    """Returns the number of rows changed, or None when no Parquet library is installed."""
    try:
        import pyarrow as pa  # type: ignore
        import pyarrow.parquet as pq  # type: ignore
    except ImportError:
        pa = None
    if pa is not None:
        table = pq.read_table(path)
        rows = table.to_pylist()
        changed = sum(_remask_row(r) for r in rows)
        if changed and apply:
            new = pa.Table.from_pylist(rows, schema=table.schema)
            _atomic_write(path, lambda tmp: pq.write_table(new, tmp))
        return changed
    try:
        import duckdb  # type: ignore
    except ImportError:
        return None
    con = duckdb.connect()
    try:
        con.execute(f"CREATE TABLE t AS SELECT * FROM read_parquet({_sql_str(path)})")
        cols = [r[0] for r in con.execute("DESCRIBE t").fetchall()]
        if not {"channel", "target"} <= set(cols):
            return 0
        pairs = con.execute("SELECT target, count(*) FROM t WHERE channel = 'listener' GROUP BY target").fetchall()
        changed = 0
        for target, n in pairs:
            new = public_route(target)
            if new != target:
                changed += n
                if target is None:
                    con.execute("UPDATE t SET target = ? WHERE channel = 'listener' AND target IS NULL", [new])
                else:
                    con.execute("UPDATE t SET target = ? WHERE channel = 'listener' AND target = ?", [new, target])
        if changed and apply:
            def write(tmp: Path) -> None:
                tmp.unlink()  # duckdb refuses to overwrite some existing files
                con.execute(f"COPY t TO {_sql_str(tmp)} (FORMAT PARQUET)")
            _atomic_write(path, write)
        return changed
    finally:
        con.close()


def run(folder: Path, apply: bool = False, out=print) -> dict:
    """Returns {"changed": {file: count}, "unchanged": [files], "skipped": [files]}."""
    if not folder.is_dir():
        raise SystemExit(f"{folder} is not a folder")
    report: dict = {"changed": {}, "unchanged": [], "skipped": []}
    for p in sorted(folder.iterdir()):
        if not p.is_file():
            continue
        if SUMMARY.match(p.name):
            n = _summary(p, apply)
        elif EVENTS.match(p.name):
            n = _jsonl(p, apply) if p.suffix == ".jsonl" else _parquet(p, apply)
        else:
            continue
        if n is None:
            report["skipped"].append(p.name)
            out(f"SKIPPED  {p.name}: needs pyarrow or duckdb to rewrite Parquet")
        elif n:
            report["changed"][p.name] = n
            out(f"{'REWROTE ' if apply else 'WOULD FIX'} {p.name}: {n} value(s) replaced by normalised routes")
        else:
            report["unchanged"].append(p.name)
    out(f"{'Applied' if apply else 'Dry run'}: {len(report['changed'])} file(s) "
        f"{'rewritten' if apply else 'to rewrite'}, {len(report['unchanged'])} already clean, "
        f"{len(report['skipped'])} skipped." + ("" if apply or not report["changed"] else " Re-run with --apply to write."))
    return report


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dir", type=Path, required=True, help="folder with the published daily files (e.g. /srv/public)")
    ap.add_argument("--apply", action="store_true", help="rewrite the files (default: dry run, nothing is written)")
    a = ap.parse_args(argv)
    run(a.dir, apply=a.apply)


if __name__ == "__main__":
    main()
