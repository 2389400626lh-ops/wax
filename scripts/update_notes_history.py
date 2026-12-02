#!/usr/bin/env python3
"""Write the update window's notes for a release, with the notes of earlier releases under it.

Sparkle shows only the offered release's notes, and the feed holds only the newest
release, so someone who skipped versions never saw what changed in between
(isaaclins/wax#764). The notes a release embeds therefore list every recent
version, newest first, each under its own version number:

    0.8.88
    • Opening or closing the queue no longer makes the sidebar and page redraw.

    0.8.87
    • Volume keys now change the loudness with the equalizer on, ...

Builds that know this layout show only the versions newer than the installed one
(SkippedVersionsReleaseNotes.swift); older builds show the whole list.

The earlier versions come from the notes embedded in the feed that is live now,
and while that holds fewer than --keep versions, from the feed's git history.
Releases whose notes say nothing a user can notice are left out, except the
release being built, and so are the Markdown release pages the feed carried before
the update window got plain-text notes (0.8.0 and older). Only the newest --keep
versions stay, so the feed stays small; when older versions were cut, the list ends
with a line that points to all release notes on GitHub.

Usage: update_notes_history.py <version> <this release's plain notes> <published feed>
           [--keep N] [--git-history]
The combined text goes to stdout.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

DEFAULT_KEEP = 200
SPARKLE = "{http://www.andymatuschak.org/xml-namespaces/sparkle}"
FEED_PATH = "docs/appcast.xml"
VERSION_LINE = re.compile(r"^\d+(\.\d+)+$")
# The filler lines the release job wrote for releases with nothing a user can notice.
NOTHING_TO_NOTICE = {"Small fixes behind the scenes.", "Small fixes and improvements."}
# Ends the list when older versions were cut. It sits in the oldest section, so builds
# that filter the list show it only to someone older than every version listed.
OLDER_NOTES = "Notes for older versions: https://github.com/isaaclins/wax/releases"
MARKDOWN_HEADING = re.compile(r"^#{1,6} ", re.MULTILINE)


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def sections(notes: str, version: str) -> list[tuple[str, str]]:
    """(version, notes) pairs of an embedded text. Text without version lines is the
    notes of `version` alone, as every release before #764 shipped them."""
    found: list[tuple[str, list[str]]] = []
    for line in notes.strip().splitlines():
        if line.strip() == OLDER_NOTES:
            continue
        if VERSION_LINE.match(line.strip()):
            found.append((line.strip(), []))
        elif found:
            found[-1][1].append(line)
        else:
            found.append((version, [line]))
    return [(v, "\n".join(lines).strip()) for v, lines in found]


def says_nothing(notes: str) -> bool:
    text = notes.strip()
    return not text or text.removeprefix("• ").strip() in NOTHING_TO_NOTICE


def feed_sections(feed: str) -> list[tuple[str, str]]:
    """The sections of every item's embedded notes in a feed."""
    try:
        root = ET.fromstring(feed.encode("utf-8"))
    except ET.ParseError:
        return []
    found = []
    for item in root.iter("item"):
        version = item.findtext(f"{SPARKLE}shortVersionString") or item.findtext("title") or ""
        if VERSION_LINE.match(version.strip()):
            found += sections(item.findtext("description") or "", version.strip())
    return found


def combine(version: str, own_notes: str, earlier: list[tuple[str, str]], keep: int = DEFAULT_KEEP) -> str:
    """The text to embed for `version`. `earlier` lists sections newest source first;
    the first notes seen for a version win."""
    if keep < 1:
        raise ValueError("keep must be at least 1")
    if not VERSION_LINE.match(version):
        raise ValueError(f"not a version: {version!r}")
    own = own_notes.strip()
    if not own:
        raise ValueError("this release has no notes")
    if VERSION_LINE.match(own.splitlines()[0].strip()):
        raise ValueError("this release's notes must not start with a version line")
    found: dict[str, str] = {version: own}
    for v, notes in earlier:
        if version_key(v) < version_key(version) and not says_nothing(notes):
            found.setdefault(v, notes)
    ordered = sorted(found, key=version_key, reverse=True)
    shown = [v for v in ordered if v == version or not MARKDOWN_HEADING.search(found[v])][:keep]
    text = "\n\n".join(f"{v}\n{found[v]}" for v in shown)
    if len(shown) < len(ordered):
        text += "\n\n" + OLDER_NOTES
    return text + "\n"


def git_feeds(repo: Path, limit: int) -> list[str]:
    """Earlier versions of the feed in git history, newest first."""
    try:
        shas = subprocess.run(
            ["git", "-C", str(repo), "log", "--format=%H", f"-n{limit}", "--", FEED_PATH],
            capture_output=True, text=True, check=True,
        ).stdout.split()
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"WARN: no git history for the feed, older notes left out: {error}", file=sys.stderr)
        return []
    feeds = []
    for sha in shas:
        shown = subprocess.run(["git", "-C", str(repo), "show", f"{sha}:{FEED_PATH}"], capture_output=True, text=True)
        if shown.returncode == 0:
            feeds.append(shown.stdout)
    return feeds


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("version", help="the version being released, e.g. 0.8.109")
    parser.add_argument("notes", type=Path, help="this release's plain-text notes")
    parser.add_argument("published_feed", type=Path, help="the feed that is live now (docs/appcast.xml)")
    parser.add_argument("--keep", type=int, default=DEFAULT_KEEP, help="how many versions the notes list")
    parser.add_argument("--git-history", action="store_true",
                        help="also read the feed's earlier versions in git while the live feed lists fewer")
    args = parser.parse_args()

    earlier = []
    if args.published_feed.exists():
        earlier = feed_sections(args.published_feed.read_text(encoding="utf-8"))
    if args.git_history and len(earlier) < args.keep:
        repo = args.published_feed.resolve().parent.parent
        for feed in git_feeds(repo, args.keep * 2):
            earlier += feed_sections(feed)
    sys.stdout.write(combine(args.version, args.notes.read_text(encoding="utf-8"), earlier, args.keep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
