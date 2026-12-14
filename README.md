# GitHub PR yearly report

Export GitHub pull request metadata for an author and year, then use DuckDB to
generate a Markdown summary or explore the data with SQL. The export includes
open, merged and closed PRs created in the selected year.

## Requirements

- Python 3.11+, [uv](https://docs.astral.sh/uv/), and
  [GitHub CLI](https://cli.github.com/) authenticated with `gh auth login`.
- Access to the repositories you want to include. Only PRs visible to the
  authenticated account are returned. The exporter uses `gh`'s active host.

## Get started

```sh
uv sync
cp config.example.toml config.toml
```

Edit `config.toml`: set the year, and optionally an organization and author.
An empty organization searches across accessible repositories; an empty author
uses the authenticated GitHub account. Output paths are relative to the config
file. To use another config file, pass `--config path/to/config.toml` to either
command.

```sh
uv run python export_prs.py
uv run python report.py
```

The first command writes JSON Lines to `data/prs.jsonl`; the second produces
`data/report.md` with state, monthly and repository totals. Running the
commands again replaces their respective outputs.

## Query with DuckDB

```sh
uv run python -c "import duckdb; print(duckdb.sql(\"SELECT repository, count(*) AS prs FROM read_json_auto('data/prs.jsonl') GROUP BY repository ORDER BY prs DESC\").fetchall())"
```

Alternatively, open the JSONL file with the DuckDB CLI or Python API. The
export includes titles, descriptions, state, timestamps, branches, review
metadata, labels and change counts. Each PR's labels, assignees and current
review requests are limited to the first 100 returned by GitHub.

## Privacy and limitations

Exports and reports may contain private repository names, PR descriptions and
other sensitive information. The default `data/` directory, `config*.toml` and
`contributions-*.md` are ignored by Git. **Review `git status`
and all files before committing or publishing**, especially if you change the
output paths or use a config name outside that pattern. This project does not publish
anything automatically.

GitHub Search results depend on account access and may change while exporting.
The exporter partitions large searches by date and stops if it detects an
incomplete result or more than 1,000 matches on a single day. Search status is
a snapshot, and counts describe PRs rather than their impact. It does not count
reviews or contributions to other people's PRs.
