"""Tests for scripts/update_notes_history.py (#764: skipped versions' notes never reached anyone)."""
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "update_notes_history.py"
spec = importlib.util.spec_from_file_location("update_notes_history", SCRIPT)
history = importlib.util.module_from_spec(spec)
spec.loader.exec_module(history)

# What 0.8.83 to 0.8.88 shipped (docs/appcast.xml at each release commit).
SHIPPED = {
    "0.8.83": "• Clicking a song in an album keeps the rest of the album queued.",
    "0.8.84": "• Hiding or showing the sidebar with ⌘S now responds almost instantly.",
    "0.8.85": "Small fixes behind the scenes.",
    "0.8.86": "• You can remove the equalizer driver now, and your Mac's sound no longer gets stuck "
    "on a device that plays nothing.",
    "0.8.87": "• Volume keys now change the loudness with the equalizer on, even on USB DAC and HDMI outputs.",
    "0.8.88": "• Opening or closing the queue no longer makes the sidebar and page redraw.",
}


def feed(version: str, embedded: str) -> str:
    """A feed as generate_appcast writes it (docs/appcast.xml)."""
    build = 94 + int(version.split(".")[2]) - 83
    return f"""<?xml version="1.0" standalone="yes"?>
<rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle" version="2.0">
    <channel>
        <title>Wax</title>
        <item>
            <title>{version}</title>
            <sparkle:version>{build}</sparkle:version>
            <sparkle:shortVersionString>{version}</sparkle:shortVersionString>
            <description sparkle:format="plain-text"><![CDATA[{embedded}
]]></description>
            <enclosure url="https://github.com/isaaclins/spotiglass/releases/download/v{version}/Wax-{version}.zip" length="1" type="application/octet-stream" sparkle:edSignature="x=="/>
        </item>
    </channel>
</rss>"""


class CombineTests(unittest.TestCase):
    def test_releasing_0_8_84_to_0_8_88_one_after_another_lists_every_version_since_0_8_83(self):
        # Replays the release job: each release reads the feed the one before published.
        published = feed("0.8.83", SHIPPED["0.8.83"])
        for version in ["0.8.84", "0.8.85", "0.8.86", "0.8.87", "0.8.88"]:
            embedded = history.combine(version, SHIPPED[version] + "\n", history.feed_sections(published))
            published = feed(version, embedded)

        self.assertEqual(
            embedded,
            "0.8.88\n" + SHIPPED["0.8.88"] + "\n\n"
            "0.8.87\n" + SHIPPED["0.8.87"] + "\n\n"
            "0.8.86\n" + SHIPPED["0.8.86"] + "\n\n"
            "0.8.84\n" + SHIPPED["0.8.84"] + "\n\n"
            "0.8.83\n" + SHIPPED["0.8.83"] + "\n",
        )

    def test_a_release_with_nothing_to_notice_still_heads_its_own_notes(self):
        earlier = [("0.8.84", SHIPPED["0.8.84"])]
        self.assertEqual(
            history.combine("0.8.85", SHIPPED["0.8.85"], earlier),
            "0.8.85\nSmall fixes behind the scenes.\n\n0.8.84\n" + SHIPPED["0.8.84"] + "\n",
        )

    def test_only_the_newest_versions_stay(self):
        earlier = [(f"0.8.{n}", f"• Change {n}.") for n in range(87, 0, -1)]
        text = history.combine("0.8.88", SHIPPED["0.8.88"], earlier, keep=3)
        self.assertEqual(
            text,
            "0.8.88\n" + SHIPPED["0.8.88"] + "\n\n0.8.87\n• Change 87.\n\n0.8.86\n• Change 86.\n\n"
            + history.OLDER_NOTES + "\n",
        )

    def test_the_pointer_to_older_notes_is_not_carried_into_the_next_release(self):
        # The next release reads the pointer back from the live feed, inside 0.8.86's section.
        published = feed("0.8.88", "0.8.88\n• A.\n\n0.8.87\n• B.\n\n0.8.86\n• C.\n\n" + history.OLDER_NOTES + "\n")
        text = history.combine("0.8.89", "• D.", history.feed_sections(published), keep=4)
        self.assertEqual(text, "0.8.89\n• D.\n\n0.8.88\n• A.\n\n0.8.87\n• B.\n\n0.8.86\n• C.\n")

    def test_markdown_release_pages_from_before_plain_notes_are_left_out(self):
        # 0.8.0 and older embedded whole GitHub release pages; the update window shows them as raw text.
        earlier = [("0.8.1", "Small fixes behind the scenes that make sign-in more reliable."),
                   ("0.8.0", "Wax plays Apple Music too.\n\n## Apple Music\n\nAdd Apple Music in the switcher.")]
        self.assertEqual(
            history.combine("0.8.2", "• Two.", earlier),
            "0.8.2\n• Two.\n\n0.8.1\nSmall fixes behind the scenes that make sign-in more reliable.\n\n"
            + history.OLDER_NOTES + "\n",
        )

    def test_versions_compare_numerically_and_newer_ones_are_ignored(self):
        earlier = [("0.8.9", "• Nine."), ("0.8.10", "• Ten."), ("0.9.0", "• From a newer feed.")]
        self.assertEqual(
            history.combine("0.8.11", "• Eleven.", earlier),
            "0.8.11\n• Eleven.\n\n0.8.10\n• Ten.\n\n0.8.9\n• Nine.\n",
        )

    def test_notes_that_start_with_a_version_line_are_refused(self):
        with self.assertRaises(ValueError):
            history.combine("0.8.88", "0.8.87\n• Something.", [])


class CommandTests(unittest.TestCase):
    def test_git_history_fills_in_releases_from_before_the_combined_notes(self):
        # The live feed at the first release with this change holds only 0.8.87's own notes;
        # the versions before it come from the feed's git history.
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git = ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.com"]
            subprocess.run(["git", "-C", tmp, "init", "-q"], check=True)
            (repo / "docs").mkdir()
            live = repo / "docs" / "appcast.xml"
            for version in ["0.8.84", "0.8.85", "0.8.86", "0.8.87"]:
                live.write_text(feed(version, SHIPPED[version]), encoding="utf-8")
                subprocess.run(git + ["add", "docs/appcast.xml"], check=True)
                subprocess.run(git + ["commit", "-q", "-m", f"release: {version}"], check=True)
            notes = repo / "notes.txt"
            notes.write_text(SHIPPED["0.8.88"] + "\n", encoding="utf-8")

            result = subprocess.run(
                [sys.executable, str(SCRIPT), "0.8.88", str(notes), str(live), "--git-history"],
                check=True, capture_output=True, text=True,
            )

            self.assertEqual(
                [line for line in result.stdout.splitlines() if history.VERSION_LINE.match(line)],
                ["0.8.88", "0.8.87", "0.8.86", "0.8.84"],
            )


if __name__ == "__main__":
    unittest.main()
