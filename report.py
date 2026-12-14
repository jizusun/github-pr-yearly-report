#!/usr/bin/env python3
"""Generate a Markdown summary of exported pull requests using DuckDB."""

import argparse
import sys
from pathlib import Path

import duckdb

from export_prs import load_config


def escape(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def render_report(path: Path) -> str:
    if not path.is_file():
        raise ValueError(f"Export not found: {path}")
    if path.stat().st_size == 0:
        return "# GitHub pull request report\n\nNo pull requests found in this export.\n"

    con = duckdb.connect()
    try:
        con.read_json(str(path), sample_size=-1).create_view("prs")
        total, repos, merged, opened, closed = con.execute(
            """SELECT count(*), count(DISTINCT repository),
                      count(*) FILTER (WHERE state = 'merged'),
                      count(*) FILTER (WHERE state = 'open'),
                      count(*) FILTER (WHERE state = 'closed') FROM prs"""
        ).fetchone()
        monthly = con.execute(
            """SELECT strftime(created_at AT TIME ZONE 'UTC', '%Y-%m'), count(*)
               FROM prs GROUP BY 1 ORDER BY 1"""
        ).fetchall()
        repositories = con.execute(
            """SELECT repository, count(*) AS total,
                      count(*) FILTER (WHERE state = 'merged') AS merged,
                      count(*) FILTER (WHERE state = 'open') AS opened,
                      count(*) FILTER (WHERE state = 'closed') AS closed
               FROM prs GROUP BY 1 ORDER BY total DESC, repository"""
        ).fetchall()
    finally:
        con.close()

    lines = [
        "# GitHub pull request report",
        "",
        f"**{total} PRs** across **{repos} repositories**: "
        f"{merged} merged, {opened} open and {closed} closed without merging.",
        "",
        "Status reflects the export snapshot. PR counts include drafts and do not "
        "measure impact or contributions through reviews.",
        "",
        "## Monthly activity",
        "",
        "Creation dates are grouped by UTC month.",
        "",
        "| Month | PRs |",
        "|---|---:|",
    ]
    lines.extend(f"| {escape(month)} | {count} |" for month, count in monthly)
    lines.extend(
        [
            "",
            "## Repositories",
            "",
            "| Repository | PRs | Merged | Open | Closed unmerged |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for repo, count, merged_count, open_count, closed_count in repositories:
        lines.append(
            f"| {escape(repo)} | {count} | {merged_count} | {open_count} | {closed_count} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    args = parser.parse_args()
    config = load_config(args.config)
    output = config.get("output", {})
    jsonl_name = output.get("jsonl", "data/prs.jsonl")
    report_name = output.get("report", "data/report.md")
    if not all(isinstance(value, str) and value for value in (jsonl_name, report_name)):
        raise ValueError("output.jsonl and output.report must be non-empty paths")
    base = args.config.resolve().parent
    jsonl_path, report_path = base / jsonl_name, base / report_name
    if report_path.resolve() in (jsonl_path.resolve(), args.config.resolve()):
        raise ValueError("Report path must differ from the export and config paths")
    report = render_report(jsonl_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    print(f"Wrote {report_path}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, duckdb.Error) as error:
        print(f"Report failed: {error}", file=sys.stderr)
        raise SystemExit(1)
