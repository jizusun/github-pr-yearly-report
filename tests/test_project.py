import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import export_prs
import report


def page(count, nodes, cursor=None):
    return {
        "data": {
            "p": {
                "issueCount": count,
                "nodes": nodes,
                "pageInfo": {"hasNextPage": cursor is not None, "endCursor": cursor},
            }
        }
    }


class ExportTests(unittest.TestCase):
    def test_paginates_and_uses_configured_scope(self):
        responses = [page(2, [{"id": "1"}], "next"), page(2, [{"id": "2"}])]
        with patch.object(export_prs, "gh_json", side_effect=responses) as gh:
            result = export_prs.fetch_range(
                "alice", "example", dt.date(2026, 1, 1), dt.date(2026, 1, 31)
            )
        self.assertEqual(result, [{"id": "1"}, {"id": "2"}])
        self.assertIn("org:example", " ".join(gh.call_args_list[0].args[0]))
        self.assertIn("after=next", gh.call_args_list[1].args[0])

    def test_splits_searches_over_github_limit(self):
        responses = [page(1001, []), page(1, [{"id": "1"}]), page(1, [{"id": "2"}])]
        with patch.object(export_prs, "gh_json", side_effect=responses):
            result = export_prs.fetch_range(
                "alice", "", dt.date(2026, 1, 1), dt.date(2026, 1, 2)
            )
        self.assertEqual(len(result), 2)

    def test_incomplete_search_raises(self):
        with patch.object(export_prs, "gh_json", return_value=page(2, [{"id": "1"}])):
            with self.assertRaisesRegex(RuntimeError, "Incomplete search"):
                export_prs.fetch_range(
                    "alice", "", dt.date(2026, 1, 1), dt.date(2026, 1, 1)
                )

    def test_single_day_over_limit_raises(self):
        with patch.object(export_prs, "gh_json", return_value=page(1001, [])):
            with self.assertRaisesRegex(RuntimeError, "1,000"):
                export_prs.fetch_range(
                    "alice", "", dt.date(2026, 1, 1), dt.date(2026, 1, 1)
                )


class ReportTests(unittest.TestCase):
    def test_report_summarizes_pr_states_and_utc_months(self):
        records = [
            {"repository": "example/a", "state": "merged", "created_at": "2026-03-31T23:30:00Z"},
            {"repository": "example/a", "state": "open", "created_at": "2026-04-01T00:30:00Z"},
            {"repository": "example/b", "state": "closed", "created_at": "2026-04-02T00:00:00Z"},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prs.jsonl"
            export_prs.write_jsonl(path, records)
            result = report.render_report(path)
        self.assertIn("**3 PRs** across **2 repositories**", result)
        self.assertIn("1 merged, 1 open and 1 closed", result)
        self.assertIn("| 2026-03 | 1 |", result)
        self.assertIn("| 2026-04 | 2 |", result)
        self.assertIn("| example/a | 2 | 1 | 1 | 0 |", result)

    def test_empty_export(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prs.jsonl"
            path.write_text("")
            self.assertIn("No pull requests found", report.render_report(path))

    def test_config_uses_toml(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text('[github]\nauthor = "alice"\nyear = 2026\n')
            self.assertEqual(export_prs.load_config(path)["github"]["author"], "alice")


if __name__ == "__main__":
    unittest.main()
