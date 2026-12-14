#!/usr/bin/env python3
"""Export an author's GitHub pull requests to JSONL."""

import argparse
import calendar
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path


FIELDS = """
id number title body state isDraft url createdAt updatedAt closedAt mergedAt
additions deletions changedFiles baseRefName headRefName reviewDecision mergeable
author { login } repository { nameWithOwner }
labels(first: 100) { nodes { name } }
assignees(first: 100) { nodes { login } }
reviewRequests(first: 100) {
  nodes {
    requestedReviewer {
      ... on User { login }
      ... on Team { name slug }
    }
  }
}
comments { totalCount }
reviews { totalCount }
milestone { title }
"""

QUERY = f"""
query($q: String!, $after: String) {{
  p: search(type: ISSUE, query: $q, first: 100, after: $after) {{
    issueCount
    pageInfo {{ hasNextPage endCursor }}
    nodes {{ ... on PullRequest {{ {FIELDS} }} }}
  }}
}}
"""


def gh_json(args: list[str]) -> dict:
    for attempt in range(5):
        result = subprocess.run(
            ["gh", *args], capture_output=True, text=True, check=False
        )
        if result.returncode == 0:
            response = json.loads(result.stdout)
            if response.get("errors"):
                raise RuntimeError(json.dumps(response["errors"], ensure_ascii=False))
            return response
        error = result.stderr.strip()
        retryable = "HTTP 502" in error or "secondary rate limit" in error.lower()
        if not retryable or attempt == 4:
            raise RuntimeError(error)
        time.sleep(min(2**attempt, 20))
    raise RuntimeError("GitHub API retry limit exceeded")


def get_author(explicit_author: str | None) -> str:
    if explicit_author:
        return explicit_author
    result = subprocess.run(
        ["gh", "api", "user", "--jq", ".login"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip())
    return result.stdout.strip()


def to_record(pr: dict) -> dict:
    requested_reviewers = []
    for item in pr["reviewRequests"]["nodes"]:
        reviewer = item.get("requestedReviewer") or {}
        if "login" in reviewer:
            requested_reviewers.append({"type": "user", "name": reviewer["login"]})
        elif "slug" in reviewer:
            requested_reviewers.append({"type": "team", "name": reviewer["slug"]})

    return {
        "id": pr["id"],
        "number": pr["number"],
        "title": pr["title"],
        "body": pr["body"],
        "state": pr["state"].lower(),
        "is_draft": pr["isDraft"],
        "url": pr["url"],
        "created_at": pr["createdAt"],
        "updated_at": pr["updatedAt"],
        "closed_at": pr["closedAt"],
        "merged_at": pr["mergedAt"],
        "repository": pr["repository"]["nameWithOwner"],
        "author": (pr.get("author") or {}).get("login"),
        "base_branch": pr["baseRefName"],
        "head_branch": pr["headRefName"],
        "review_decision": pr["reviewDecision"],
        "mergeable": pr["mergeable"],
        "additions": pr["additions"],
        "deletions": pr["deletions"],
        "changed_files": pr["changedFiles"],
        "labels": [item["name"] for item in pr["labels"]["nodes"]],
        "assignees": [item["login"] for item in pr["assignees"]["nodes"]],
        "requested_reviewers": requested_reviewers,
        "comments_count": pr["comments"]["totalCount"],
        "reviews_count": pr["reviews"]["totalCount"],
        "milestone": (pr.get("milestone") or {}).get("title"),
    }


def load_config(path: Path) -> dict:
    with path.open("rb") as file:
        config = tomllib.load(file)
    if not isinstance(config.get("github", {}), dict) or not isinstance(
        config.get("output", {}), dict
    ):
        raise ValueError("github and output must be TOML tables")
    return config


def fetch_range(author: str, org: str, start: dt.date, end: dt.date) -> list[dict]:
    scope = f" org:{org}" if org else ""
    search = f"author:{author}{scope} type:pr created:{start}..{end}"

    def get_page(cursor: str | None = None) -> dict:
        command = ["api", "graphql", "-f", f"query={QUERY}", "-f", f"q={search}"]
        if cursor:
            command.extend(["-f", f"after={cursor}"])
        return gh_json(command)["data"]["p"]

    page = get_page()
    expected = page["issueCount"]
    if expected > 1000:
        if start == end:
            raise RuntimeError(f"More than 1,000 PRs on {start}; narrow the scope")
        midpoint = start + (end - start) // 2
        return fetch_range(author, org, start, midpoint) + fetch_range(
            author, org, midpoint + dt.timedelta(days=1), end
        )

    records = list(page["nodes"])
    while page["pageInfo"]["hasNextPage"]:
        cursor = page["pageInfo"]["endCursor"]
        if not cursor:
            raise RuntimeError(f"Missing pagination cursor for {search}")
        page = get_page(cursor)
        records.extend(page["nodes"])
    if len(records) != expected:
        raise RuntimeError(
            f"Incomplete search for {search}: got {len(records)} of {expected}; retry"
        )
    print(f"Fetched {search}: {len(records)}", file=sys.stderr)
    return records


def write_jsonl(output: Path, records: list[dict]) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=output.parent, delete=False
        ) as file:
            temp_name = file.name
            for record in records:
                file.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        os.replace(temp_name, output)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    args = parser.parse_args()

    config = load_config(args.config)
    github = config.get("github", {})
    org = github.get("org", "")
    configured_author = github.get("author", "")
    year = github.get("year", dt.date.today().year)
    output_name = config.get("output", {}).get("jsonl", "data/prs.jsonl")
    if not isinstance(org, str) or not isinstance(configured_author, str):
        raise ValueError("github.org and github.author must be strings")
    if any(value and not re.fullmatch(r"[A-Za-z0-9-]+", value) for value in (org, configured_author)):
        raise ValueError("github.org and github.author must be GitHub logins")
    if type(year) is not int or not 1 <= year <= 9999:
        raise ValueError("github.year must be an integer from 1 to 9999")
    if not isinstance(output_name, str) or not output_name:
        raise ValueError("output.jsonl must be a non-empty path")
    author = get_author(configured_author or None)
    output = args.config.resolve().parent / output_name
    if output.resolve() == args.config.resolve():
        raise ValueError("Output path must differ from the config path")

    records = []
    for month in range(1, 13):
        last_day = calendar.monthrange(year, month)[1]
        start = dt.date(year, month, 1)
        end = dt.date(year, month, last_day)
        records.extend(to_record(pr) for pr in fetch_range(author, org, start, end))

    unique = {record["url"]: record for record in records}
    ordered = sorted(unique.values(), key=lambda record: record["created_at"])
    write_jsonl(output, ordered)

    print(f"Exported {len(ordered)} PRs to {output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        print(f"Export failed: {error}", file=sys.stderr)
        raise SystemExit(1)
