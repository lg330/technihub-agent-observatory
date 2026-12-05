"""Build an upload-ready dataset folder (Hugging Face or Kaggle) from the daily public exports.

Reads a local copy of the public folder (summary-<day>.json and events-<day>.parquet or .jsonl,
as written by analytics/exporter.py) and writes a flat folder with the data files, a dataset card
(README.md with YAML front matter), Kaggle's dataset-metadata.json and a manifest with checksums.
It makes no network calls and uploads nothing.

    python scripts/export_dataset.py --src ./public-copy --out ./dataset-out

Only finished UTC days are taken (today's files are still rewritten every hour) unless
--include-today is given. Files whose fields are not the documented public fields are refused, and so
are files whose listener rows carry anything other than a normalised route (files exported by older
versions: clean them first with scripts/remask_public_exports.py).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analytics.exporter import DAILY_FILE  # noqa: E402
from observatory.core.pathmask import public_route  # noqa: E402
from observatory import discovery  # noqa: E402

DEFAULT_SLUG = "technihub-agent-observatory"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _check_summary(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    extra = set(data) - set(discovery.SUMMARY_FIELDS) if isinstance(data, dict) else {"<not an object>"}
    if extra:
        raise ValueError(f"{path.name}: unexpected fields {sorted(extra)}")
    probes = data.get("listener_probes_by_path") or {}
    if any(k != "other" and public_route(k) != k for k in probes):
        raise ValueError(f"{path.name}: listener paths are not normalised routes; run scripts/remask_public_exports.py")


def _check_route(name: str, channel, target) -> None:
    if channel == "listener" and public_route(target) != target:
        raise ValueError(f"{name}: listener target is not a normalised route; run scripts/remask_public_exports.py")


def _check_events(path: Path) -> int | None:
    """Returns the number of rows (None if it cannot be counted without pyarrow)."""
    allowed = set(discovery.EVENT_COLUMNS)
    if path.suffix == ".jsonl":
        rows = 0
        with open(path, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                row = json.loads(line)
                extra = set(row) - allowed if isinstance(row, dict) else {"<not an object>"}
                if extra:
                    raise ValueError(f"{path.name} line {n}: unexpected fields {sorted(extra)}")
                _check_route(f"{path.name} line {n}", row.get("channel"), row.get("target"))
                rows += 1
        return rows
    try:
        import pyarrow.parquet as pq  # type: ignore
    except ImportError:
        return None
    pf = pq.ParquetFile(path)
    extra = set(pf.schema_arrow.names) - allowed
    if extra:
        raise ValueError(f"{path.name}: unexpected columns {sorted(extra)}")
    if {"channel", "target"} <= set(pf.schema_arrow.names):
        cols = pq.read_table(path, columns=["channel", "target"]).to_pydict()
        for channel, target in zip(cols["channel"], cols["target"]):
            _check_route(path.name, channel, target)
    return pf.metadata.num_rows


def build(src: Path, out: Path, today: date | None = None, include_today: bool = False, fmt: str = "auto",
          kaggle_owner: str = "KAGGLE_USERNAME", slug: str = DEFAULT_SLUG) -> dict:
    today = today or datetime.now(timezone.utc).date()
    found: dict[str, set[str]] = {}
    for p in src.iterdir():
        m = DAILY_FILE.match(p.name)
        if m and p.is_file():
            found.setdefault(m.group(2), set()).add(f"{m.group(1)}.{m.group(3)}")
    days = sorted(d for d, kinds in found.items() if "summary.json" in kinds
                  and (include_today or date.fromisoformat(d) < today))
    if fmt == "auto":
        fmt = "parquet" if days and all("events.parquet" in found[d] for d in days) else "jsonl"
    skipped = [d for d in days if f"events.{fmt}" not in found[d]]
    days = [d for d in days if d not in skipped]
    if not days:
        raise SystemExit(f"No finished day with summary-<day>.json and events-<day>.{fmt} in {src}")
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty; choose a new folder")
    out.mkdir(parents=True, exist_ok=True)

    files, total_rows = [], 0
    for d in days:
        summary, events = src / f"summary-{d}.json", src / f"events-{d}.{fmt}"
        _check_summary(summary)
        rows = _check_events(events)
        total_rows = None if rows is None or total_rows is None else total_rows + rows
        for f, r in ((summary, None), (events, rows)):
            shutil.copyfile(f, out / f.name)
            files.append({"name": f.name, "bytes": f.stat().st_size, "sha256": _sha256(out / f.name),
                          **({"rows": r} if r is not None else {})})

    (out / "README.md").write_text(discovery.dataset_card(days[0], days[-1], len(days), fmt, total_rows), encoding="utf-8")
    (out / "dataset-metadata.json").write_text(
        discovery.dumps(discovery.kaggle_metadata(kaggle_owner, slug, days[0], days[-1], fmt)), encoding="utf-8")
    manifest = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "first_day": days[0],
                "last_day": days[-1], "event_format": fmt, "rows": total_rows, "skipped_days": skipped, "files": files}
    (out / "manifest.json").write_text(discovery.dumps(manifest), encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--src", type=Path, required=True, help="local folder with the daily public files")
    ap.add_argument("--out", type=Path, required=True, help="new or empty folder for the dataset")
    ap.add_argument("--format", choices=("auto", "parquet", "jsonl"), default="auto",
                    help="event file format (auto: parquet when every day has it)")
    ap.add_argument("--include-today", action="store_true", help="also take the current, unfinished UTC day")
    ap.add_argument("--kaggle-owner", default="KAGGLE_USERNAME", help="Kaggle user or organisation for dataset-metadata.json")
    ap.add_argument("--slug", default=DEFAULT_SLUG, help="dataset slug")
    a = ap.parse_args(argv)
    m = build(a.src, a.out, include_today=a.include_today, fmt=a.format, kaggle_owner=a.kaggle_owner, slug=a.slug)
    print(f"{len(m['files']) // 2} days ({m['first_day']} to {m['last_day']}), format {m['event_format']}, "
          f"rows {m['rows'] if m['rows'] is not None else 'not counted'}; skipped {m['skipped_days'] or 'none'} -> {a.out}")


if __name__ == "__main__":
    main()
