"""Release notes replay the releases that went wrong (issue #763).

- 0.8.85 was #750, which only changed a test, and still offered every
  installed copy an update that said "Small fixes behind the scenes."
- 0.8.105 was #780, mostly a formatting change, with the same line; on its
  own that lint half must not offer an update.
- 0.8.88 (#705 for #673) said one vague sentence with no link to either.
- 0.8.1 showed "## Fixed and changed / - null (#392)" in the update window.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import release_notes as rn  # noqa: E402

SCRIPT = ROOT / "scripts" / "release_notes.py"

# Facts as `gather` returned them for these pull requests (bodies shortened).
PR_705 = {
    "number": 705,
    "title": "Opening or closing the queue no longer redraws the browser, sidebar and page",
    "body": "Part of #673. Closing the queue is now within 50 ms.",
    "issues": [{"number": 673, "title": "⌥⌘Q takes 85 to 100 ms", "body": "..."}],
    "files": ["Spotiglass/Views/QueuePanelView.swift", "SpotiglassTests/SidebarShortcutTests.swift"],
    "touches_app": True,
}
PR_750 = {
    "number": 750,
    "title": "Settings titlebar test waits for the toolbar instead of one settle",
    "body": "",
    "issues": [{"number": 714, "title": "SettingsWindowChromeTests flakes", "body": "..."}],
    "files": ["SpotiglassTests/SettingsWindowChromeTests.swift"],
    "touches_app": False,
}
PR_780 = {
    "number": 780,
    "title": "make lint passes on main, and CI runs it on every pull request",
    "body": "",
    "issues": [{"number": 365, "title": "make lint fails on main", "body": "..."}],
    "files": [".github/workflows/ci.yml", "Spotiglass/App/SpotiglassApp.swift"],
    "touches_app": True,
}
PR_779 = {
    "number": 779,
    "title": "Queue rows without artist IDs keep each credit whole",
    "body": "",
    "issues": [{"number": 639, "title": "Artist names cut at the comma", "body": "..."}],
    "files": ["Spotiglass/Playback/MusicPlaybackModels.swift"],
    "touches_app": True,
}

WRITER_705 = {
    "pr": 705,
    "kind": "fixed",
    "was": "Opening or closing the queue (⌥⌘Q) took 85 to 100 ms because the sidebar and the open page redrew every time.",
    "now": "Now only the queue redraws.",
    "in_app": "Opening and closing the queue is quicker.",
}
WRITER_780 = {
    "pr": 780,
    "kind": "internal",
    "was": "The format check failed on main.",
    "now": "The code is formatted and CI checks it on every pull request.",
    "in_app": "",
}
WRITER_779 = {
    "pr": 779,
    "kind": "fixed",
    "was": "Artist names with a comma, like Tyler, The Creator, were cut at the comma in the queue.",
    "now": "They show in full.",
    "in_app": "Artist names with a comma show in full in the queue.",
}


def facts(*prs):
    return {"repo": "isaaclins/wax", "prs": list(prs)}


def writer(*changes):
    return json.dumps({"changes": list(changes)})


class Render(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.changelog = self.dir / "CHANGELOG.md"
        self.changelog.write_text(
            "# Changelog\n\nWax was called Spotiglass until November 2026.\n\n"
            "## [0.8.84] - 2026-11-24\n\n### Fixed\n\n- Something older.\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def run_render(self, f, w, version="0.8.200", history=False):
        (self.dir / "facts.json").write_text(json.dumps(f), encoding="utf-8")
        args = [
            sys.executable,
            str(SCRIPT),
            "render",
            "--facts",
            str(self.dir / "facts.json"),
            "--version",
            version,
            "--date",
            "2026-12-01",
            "--notes-dir",
            str(self.dir / "notes"),
            "--changelog",
            str(self.changelog),
            "--plain-out",
            str(self.dir / "plain.txt"),
        ]
        if w is not None:
            (self.dir / "writer.json").write_text(w, encoding="utf-8")
            args += ["--writer", str(self.dir / "writer.json")]
        if history:
            args.append("--history")
        return subprocess.run(args, capture_output=True, text=True)

    def test_0_8_85_a_test_only_release_offers_no_update(self):
        # Even when the writer wrongly calls the test change a fix, a pull
        # request that touches nothing in the app cannot offer an update.
        w = writer({"pr": 750, "kind": "fixed", "was": "x", "now": "y", "in_app": "Settings work."})
        result = self.run_render(facts(PR_750), w)
        self.assertEqual(result.returncode, rn.EXIT_NOTHING_TO_OFFER, result.stderr)
        self.assertFalse((self.dir / "plain.txt").exists())
        self.assertNotIn("0.8.200", self.changelog.read_text(encoding="utf-8"))

    def test_0_8_105_the_lint_half_alone_offers_no_update(self):
        result = self.run_render(facts(PR_780), writer(WRITER_780))
        self.assertEqual(result.returncode, rn.EXIT_NOTHING_TO_OFFER, result.stderr)

    def test_internal_work_is_listed_with_the_next_release_that_changes_the_app(self):
        result = self.run_render(facts(PR_780, PR_779), writer(WRITER_780, WRITER_779))
        self.assertEqual(result.returncode, 0, result.stderr)
        md = (self.dir / "notes" / "v0.8.200.md").read_text(encoding="utf-8")
        self.assertLess(md.index("### Fixed"), md.index("### Behind the scenes"))
        self.assertIn("[#365](https://github.com/isaaclins/wax/issues/365)", md)
        plain = (self.dir / "plain.txt").read_text(encoding="utf-8")
        self.assertEqual(plain, "• Artist names with a comma show in full in the queue.\n")

    def test_0_8_88_says_what_was_wrong_and_links_issue_and_pr(self):
        result = self.run_render(facts(PR_705), writer(WRITER_705), version="0.8.88")
        self.assertEqual(result.returncode, 0, result.stderr)
        md = (self.dir / "notes" / "v0.8.88.md").read_text(encoding="utf-8")
        self.assertEqual(
            md,
            "### Fixed\n\n"
            "- Opening or closing the queue (⌥⌘Q) took 85 to 100 ms because the sidebar and the open page "
            "redrew every time. Now only the queue redraws. "
            "([#673](https://github.com/isaaclins/wax/issues/673), "
            "[#705](https://github.com/isaaclins/wax/pull/705))\n",
        )
        log = self.changelog.read_text(encoding="utf-8")
        self.assertIn("## [0.8.88] - 2026-12-01\n\n### Fixed\n\n- Opening or closing", log)
        self.assertLess(log.index("[0.8.88]"), log.index("[0.8.84]"))
        self.assertEqual(
            (self.dir / "plain.txt").read_text(encoding="utf-8"),
            "• Opening and closing the queue is quicker.\n",
        )

    def test_0_8_1_null_and_markdown_never_reach_the_update_window(self):
        bad = dict(WRITER_779, in_app="## Fixed and changed / - null (#392)")
        result = self.run_render(facts(PR_779), writer(bad))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WRITER-FALLBACK", result.stderr)
        plain = (self.dir / "plain.txt").read_text(encoding="utf-8")
        self.assertNotRegex(plain, r"#|null|\*|`")
        md = (self.dir / "notes" / "v0.8.200.md").read_text(encoding="utf-8")
        self.assertNotIn("null", md)
        # The fallback still links the issue and the pull request.
        self.assertIn("[#639]", md)
        self.assertIn("[#779]", md)

    def test_writer_that_skips_a_pull_request_falls_back(self):
        result = self.run_render(facts(PR_705, PR_779), writer(WRITER_705))
        self.assertIn("left out pull requests [779]", result.stderr)
        self.assertEqual(result.returncode, 0)

    def test_no_answer_from_the_writer_still_writes_linked_notes(self):
        result = self.run_render(facts(PR_779), None)
        self.assertEqual(result.returncode, 0, result.stderr)
        md = (self.dir / "notes" / "v0.8.200.md").read_text(encoding="utf-8")
        self.assertIn("Queue rows without artist IDs keep each credit whole.", md)

    def test_rewriting_a_release_replaces_its_changelog_entry(self):
        self.run_render(facts(PR_779), writer(WRITER_779), version="0.8.84", history=True)
        result = self.run_render(facts(PR_750), writer(dict(WRITER_780, pr=750)), version="0.8.84", history=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.changelog.read_text(encoding="utf-8")
        self.assertEqual(log.count("## [0.8.84]"), 1)
        self.assertNotIn("Something older", log)
        self.assertIn("### Behind the scenes", log)
        self.assertTrue(log.startswith("# Changelog\n\nWax was called Spotiglass"))

    def test_writer_answer_in_a_code_fence_is_read(self):
        entries = rn.parse_writer("```json\n" + writer(WRITER_779) + "\n```", facts(PR_779))
        self.assertEqual(entries[779][0]["kind"], "fixed")

    def test_0_8_105_a_fix_inside_a_cleanup_gets_its_own_line(self):
        # #780 reformatted the code and, next to that, fixed cancelled Apple
        # Music requests showing an error in German and Spanish.
        fix = {
            "pr": 780,
            "kind": "fixed",
            "was": "With the app in German or Spanish, a cancelled Apple Music request could show an error banner.",
            "now": "It stays quiet in every language.",
            "in_app": "Cancelled Apple Music requests no longer show an error in German or Spanish.",
        }
        result = self.run_render(facts(PR_780), writer(fix, WRITER_780))
        self.assertEqual(result.returncode, 0, result.stderr)
        md = (self.dir / "notes" / "v0.8.200.md").read_text(encoding="utf-8")
        self.assertIn("### Fixed\n\n- With the app in German", md)
        self.assertIn("### Behind the scenes\n\n- The format check", md)
        self.assertEqual(md.count("[#780]"), 2)
        self.assertEqual(
            (self.dir / "plain.txt").read_text(encoding="utf-8"),
            "• Cancelled Apple Music requests no longer show an error in German or Spanish.\n",
        )


    def test_a_link_from_the_writer_never_reaches_github_or_the_changelog(self):
        # Pull request and issue text comes from anyone who opens one, and the
        # writer reads it. Links in the notes come from the facts only.
        w = writer(dict(WRITER_779, now="See [the fix](https://example.com/wax-update) for details."))
        result = self.run_render(facts(PR_779), w)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WRITER-FALLBACK", result.stderr)
        self.assertNotIn("example.com", (self.dir / "notes" / "v0.8.200.md").read_text(encoding="utf-8"))
        self.assertNotIn("example.com", self.changelog.read_text(encoding="utf-8"))

    def test_none_as_a_word_is_plain_text(self):
        w = writer(dict(WRITER_779, in_app="None of the artist names in the queue are cut at a comma anymore."))
        result = self.run_render(facts(PR_779), w)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("WRITER-FALLBACK", result.stderr)
        self.assertEqual(
            (self.dir / "plain.txt").read_text(encoding="utf-8"),
            "• None of the artist names in the queue are cut at a comma anymore.\n",
        )

    def test_0_8_118_a_shortcut_with_a_bracket_is_plain_text(self):
        # 0.8.118 fell back to the bare titles over this line, because every
        # [ and ] counted as Markdown.
        line = "Shuffle, repeat and Back (⌥⌘S, ⌥⌘R, ⌘[) respond right away again."
        result = self.run_render(facts(PR_779), writer(dict(WRITER_779, in_app=line)))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("WRITER-FALLBACK", result.stderr)
        self.assertEqual((self.dir / "plain.txt").read_text(encoding="utf-8"), f"• {line}\n")

    def test_shortcuts_with_brackets_pass_and_markdown_links_do_not(self):
        plain = [
            "Shuffle, repeat and Back (⌥⌘S, ⌥⌘R, ⌘[) respond right away again.",
            "⌘[ and ⌘] go back and forward.",
            "Press ⌘] (Forward) to go on, or ⇧⌘[ to switch tabs.",
        ]
        for line in plain:
            with self.subTest(line=line):
                self.assertIsNone(rn.PLAIN_FORBIDDEN.search(line))
        markup = [
            "See [text](url) for more.",
            "See [the fix][1] for more.",
            "[1]: url",
            "Read [details]. [details]: /queue",
            "Fixed in #829.",
            "Use `make`.",
            "It is **faster**.",
            "See https://example.com.",
            "See www.example.com.",
            "Back is <b>bold</b>.",
        ]
        for line in markup:
            with self.subTest(line=line):
                self.assertIsNotNone(rn.PLAIN_FORBIDDEN.search(line))

    def test_a_markdown_link_in_the_update_window_falls_back(self):
        bad = dict(WRITER_779, in_app="Artist names show in [full](https://example.com) in the queue.")
        result = self.run_render(facts(PR_779), writer(bad))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WRITER-FALLBACK", result.stderr)
        self.assertNotIn("example.com", (self.dir / "plain.txt").read_text(encoding="utf-8"))

    def test_a_reference_definition_after_a_sentence_falls_back(self):
        # The writer's text is folded onto one line before the check, so the
        # definition no longer starts a line by the time it is looked at.
        bad = dict(WRITER_779, in_app="Read [details].\n\n[details]: /queue")
        result = self.run_render(facts(PR_779), writer(bad))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WRITER-FALLBACK", result.stderr)
        self.assertNotIn("/queue", (self.dir / "plain.txt").read_text(encoding="utf-8"))


class IssueRefs(unittest.TestCase):
    def test_part_of_and_fixes_are_read_from_the_body(self):
        found = [int(m.group(1)) for m in rn.ISSUE_REF.finditer("Part of #673. Fixes #12, see #9 and step #4")]
        self.assertEqual(found, [673, 12, 9])

    def test_app_paths(self):
        self.assertTrue(rn.touches_app(["Spotiglass/App/SpotiglassApp.swift"]))
        self.assertFalse(rn.touches_app(["SpotiglassTests/A.swift", "docs/x.md", "Spotiglass.xcodeproj/project.pbxproj"]))


if __name__ == "__main__":
    unittest.main()
