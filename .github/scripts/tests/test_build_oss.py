"""Checks for selection mistakes and accidental changes outside the OSS block."""
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "build_oss.py"
spec = importlib.util.spec_from_file_location("build_oss", path)
oss = importlib.util.module_from_spec(spec); spec.loader.exec_module(oss)


def pr(repo="upstream/sdk", state="MERGED", **fields):
    row = {"repository": {"nameWithOwner": repo, "isPrivate": False, "licenseInfo": {"spdxId": "MIT"}},
           "author": {"login": "Muneer320"}, "state": state, "mergedAt": "2026-11-01" if state == "MERGED" else None,
           "url": f"https://github.com/{repo}/pull/1", "number": 1, "title": "Fix SDK", "isDraft": False}
    row.update(fields); return row


class OssTests(unittest.TestCase):
    def setUp(self):
        self.config = {"user": "Muneer320", "exclude_owners": ["Muneer320"],
                       "exclude_repositories": ["team/project"],
                       "projects": [{"repository": "upstream/sdk", "license": "MIT", "label": "SDK", "summary": "SDK fixes."},
                                    {"repository": "team/project", "license": "MIT", "label": "Team", "summary": "Excluded even if selected."}]}

    def test_scope_and_status(self):
        rows = [pr(), pr("team/project"), pr("Muneer320/tool"), pr("unknown/tool"),
                pr(state="CLOSED"), pr(author={"login": "someone-else"}),
                pr(repository={"nameWithOwner": "upstream/sdk", "isPrivate": True})]
        selected, unreviewed = oss.select_prs(rows, self.config)
        self.assertEqual([r["url"] for r in selected], [rows[0]["url"]])
        self.assertEqual(unreviewed, ["unknown/tool"])
        self.config["projects"][0]["summary"] = ""
        self.assertIn("Fix SDK", oss.build_block(selected, self.config, "16 Nov 2026"))
        selected, _ = oss.select_prs([pr(repository={"nameWithOwner": "upstream/sdk", "isPrivate": False, "licenseInfo": None})], self.config)
        self.assertEqual(len(selected), 1)  # Reviewed projects do not depend on license auto-detection.

    def test_readme_boundaries_and_draft_escaping(self):
        row = pr(state="OPEN", isDraft=True, title="fix | [link](bad) <img>")
        self.config['projects'][0]['summary'] = ''
        self.config['highlights'] = [{'label': 'SDK', 'repositories': ['upstream/sdk'], 'summary': 'SDK fixes.'}]
        merged = pr(number=2, url='https://github.com/upstream/sdk/pull/2', title=row['title'])
        block = oss.build_block([row, merged], self.config, "16 Nov 2026")
        original = "before\n" + oss.START + "old\n" + oss.END + "\nHolopin\n<!--STATS:START-->untouched"
        updated = oss.replace_block(original, block)
        self.assertTrue(updated.startswith("before\n")); self.assertTrue(updated.endswith("\nHolopin\n<!--STATS:START-->untouched"))
        self.assertIn("Draft #1", block); self.assertIn("&#124;", block); self.assertNotIn("<img>", block)
        self.assertNotIn('In review', block)
        with self.assertRaises(ValueError): oss.replace_block(original + oss.END, block)

    def test_api_failure_does_not_rewrite_readme(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / ".github").mkdir()
            import json
            (root / ".github/oss-projects.json").write_text(json.dumps(self.config))
            readme = root / "README.md"; content = "before" + oss.START + "last good" + oss.END + "after"; readme.write_text(content)
            with patch.object(oss, "ROOT", root), patch.object(oss, "fetch_prs", side_effect=RuntimeError("API unavailable")):
                with self.assertRaises(RuntimeError): oss.main()
            self.assertEqual(readme.read_text(), content)

    def test_featured_statuses_change_after_merge_and_reports_are_not_prs(self):
        self.config['highlights'] = [
            {'label': 'SDK', 'repositories': ['upstream/sdk'], 'summary': 'Fix a boundary.'},
            {'label': 'Report', 'report': 'vendor/runtime', 'summary': 'Public reproduction.'}]
        report = {'repository': 'vendor/runtime', 'number': 9, 'fix_pr': 10,
                  'issue_url': 'https://github.com/vendor/runtime/issues/9',
                  'fix_url': 'https://github.com/vendor/runtime/pull/10', 'fix_merged': True}
        block = oss.build_block([pr(state='OPEN')], self.config, '19 Nov 2026', [report])
        self.assertIn('1 open PR', block)
        self.assertIn('Bug report · Upstream fix merged', block)
        self.assertIn('Maintainer fix #10', block)
        self.assertIn('<h3>0</h3>', block)  # A report is never a merged authored PR.
        updated = oss.build_block([pr()], self.config, '19 Nov 2026', [report])
        self.assertIn('1 merged PR', updated)
        self.assertNotIn('Open #1', updated)

    def test_exclusions_override_highlights_and_duplicate_results(self):
        self.config['exclude_owners'].append('Friend')
        self.config['projects'].append({'repository': 'Friend/sdk', 'label': 'Friend', 'summary': ''})
        selected, _ = oss.select_prs([pr(), pr(), pr('Friend/sdk')], self.config)
        self.assertEqual(len(selected), 1)

    def test_report_failure_preserves_last_successful_readme(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / '.github').mkdir()
            import json
            (root / '.github/oss-projects.json').write_text(json.dumps(self.config))
            readme = root / 'README.md'; original = 'before' + oss.START + 'good' + oss.END + 'after'
            readme.write_text(original)
            with patch.object(oss, 'ROOT', root), patch.object(oss, 'fetch_prs', return_value=[pr()]), patch.object(oss, 'fetch_reports', side_effect=RuntimeError('Report unavailable')):
                with self.assertRaises(RuntimeError): oss.main()
            self.assertEqual(readme.read_text(), original)

    def test_merged_examples_keep_complete_totals_and_separate_reports(self):
        self.config['highlights'] = [{'label': 'SDK', 'repositories': ['upstream/sdk'],
            'summary': 'SDK fixes.', 'featured_prs': [2], 'merged_only': True}]
        rows = [pr(), pr(number=2, url='https://github.com/upstream/sdk/pull/2'),
                pr(state='OPEN', number=3, url='https://github.com/upstream/sdk/pull/3')]
        report = {'repository': 'vendor/runtime', 'number': 9, 'fix_pr': 10,
            'issue_url': 'https://github.com/vendor/runtime/issues/9',
            'fix_url': 'https://github.com/vendor/runtime/pull/10', 'fix_merged': True}
        block = oss.build_block(rows, self.config, '30 Nov 2026', [report])
        card = block.split('### [SDK]')[1].split('</td>')[0]
        self.assertIn('2 merged PRs', card)
        self.assertIn('Merged #2', card)
        self.assertNotIn('Merged #1', card)
        self.assertNotIn('Open #3', card)
        self.assertIn('[#1]', block)  # Still present in the full merged record.
        self.assertIn('My report #9', block)  # Reports remain visible outside cards.
        self.assertIn('Merged OSS PRs', block)
        self.assertIn('Projects with merged work', block)
        self.assertNotIn('Open OSS PRs', block)


if __name__ == "__main__": unittest.main()
