#!/usr/bin/env python3
"""Release notes for Wax: one source, two outputs.

Every release has two readers:

- People on GitHub and in CHANGELOG.md, who want to know what was wrong, what
  is different now, and which issue and pull request it was. They get Markdown
  with links, grouped into Fixed / New / Improved / Behind the scenes.
- People in the app's update window, which shows the notes as plain text
  (0.8.1 once showed "## Fixed and changed / - null (#392)" there). They get
  one plain sentence per change they could notice, and nothing else.

The steps, in the order a release runs them:

  gather   PR numbers -> facts JSON (titles, bodies, linked issues, files)
  prompt   facts JSON -> the prompt for the writer
  render   facts JSON + the writer's JSON -> docs/release-notes/vX.md,
           the plain text for Sparkle and the CHANGELOG.md entry.
           Exits with 3 (and writes nothing) when no change can be noticed
           in the app, so no update is offered for it; those pull requests
           are listed with the next release instead.
  sync-github   sets each GitHub release's text to its docs/release-notes file.

The writer returns one or more changes per pull request:
  {"pr": 705, "kind": "fixed|new|improved|internal",
   "was": "what was wrong, as you would have noticed it",
   "now": "what is different now",
   "in_app": "one plain sentence for the update window"}
Links come from the facts, never from the writer, so they are always right.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = "isaaclins/wax"

# Folders whose files end up in the app people install. A pull request that
# touches none of them (tests, docs, CI, scripts, the website) cannot change
# anything for them.
APP_PATHS = (
    "Spotiglass/",
    "SpotiglassEQDriver/",
    "SpotiglassEQPrivilegedHelper/",
)

KINDS = ("fixed", "new", "improved", "internal")
HEADINGS = {
    "fixed": "Fixed",
    "new": "New",
    "improved": "Improved",
    "internal": "Behind the scenes",
}
# Order the groups the way the issue asks for: Fixed / New / Improved.
ORDER = ("fixed", "new", "improved", "internal")

EXIT_NOTHING_TO_OFFER = 3

# Issue numbers a pull request body names on purpose ("Fixes #1", "Part of #2").
ISSUE_REF = re.compile(
    r"\b(?:fix(?:es|ed)?|close[sd]?|resolve[sd]?|part of|refs?|for|see)\s+#(\d+)",
    re.IGNORECASE,
)

# Plain text for the update window: no Markdown, no numbers with #, no links.
# A JSON null never gets here as a word (_clean turns non-strings into ""),
# so ordinary English like "None of your playlists" stays allowed.
# A bracket alone is fine: shortcuts like ⌘[ and ⌘] are written with it (0.8.118
# fell back to the titles over "Back (⌘[)"). Only the bracket shapes of a
# Markdown link are out: [text](url), [text][ref] and a [ref]: url definition.
# The text is checked after _clean folded it onto one line, so a definition is
# caught wherever it sits, not only at the start of a line.
PLAIN_FORBIDDEN = re.compile(
    r"#|\*|`|<|>|https?://|www\.|\]\(|\]\[|\[[^\[\]]*\]:|\bnull\b|\bundefined\b"
)
# Markdown prose: anything goes except a leaked null, an issue number or a link
# the writer made up (the real links are added from the facts, never the writer).
PROSE_FORBIDDEN = re.compile(r"\bnull\b|\bundefined\b|#\d|https?://|www\.|\]\(")


def touches_app(files: list[str]) -> bool:
    return any(f.startswith(APP_PATHS) for f in files)


# ---------------------------------------------------------------- gather


def _gh_json(args: list[str]):
    out = subprocess.check_output(["gh", *args], text=True)
    return json.loads(out)


def _is_issue(repo: str, number: int) -> dict | None:
    try:
        data = _gh_json(["api", f"repos/{repo}/issues/{number}"])
    except subprocess.CalledProcessError:
        return None
    if "pull_request" in data:
        return None
    return data


def _trim(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    # Drop images and HTML comments: they only cost the writer tokens.
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"<img[^>]*>", "", text)
    return text[:limit].strip()


def gather(repo: str, prs: list[int]) -> dict:
    facts = {"repo": repo, "prs": []}
    for n in prs:
        pr = _gh_json(
            [
                "pr",
                "view",
                str(n),
                "-R",
                repo,
                "--json",
                "number,title,body,files,closingIssuesReferences",
            ]
        )
        numbers: list[int] = [i["number"] for i in pr.get("closingIssuesReferences") or []]
        for m in ISSUE_REF.finditer(pr.get("body") or ""):
            k = int(m.group(1))
            if k not in numbers and k != n:
                numbers.append(k)
        issues = []
        for k in numbers[:4]:
            data = _is_issue(repo, k)
            if data is None:
                continue
            issues.append(
                {
                    "number": k,
                    "title": data.get("title") or "",
                    "body": _trim(data.get("body"), 2500),
                }
            )
        files = [f["path"] for f in pr.get("files") or []]
        facts["prs"].append(
            {
                "number": n,
                "title": pr.get("title") or "",
                "body": _trim(pr.get("body"), 2500),
                "issues": issues,
                "files": files,
                "touches_app": touches_app(files),
            }
        )
    return facts


# ---------------------------------------------------------------- prompt


def prompt(facts: dict) -> str:
    blocks = []
    for pr in facts["prs"]:
        lines = [f"=== Pull request {pr['number']}: {pr['title']}"]
        lines.append(
            "Changes the installed app: "
            + ("yes" if pr["touches_app"] else "NO (tests, docs, CI or tooling only)")
        )
        if pr["body"]:
            lines.append("Description:\n" + pr["body"])
        for issue in pr["issues"]:
            lines.append(f"--- Issue {issue['number']}: {issue['title']}\n{issue['body']}")
        blocks.append("\n".join(lines))
    return f"""You write the release notes for Wax, a macOS music player for Spotify and Apple Music.
Below are the pull requests in this release, with their descriptions and the issues they belong to.

For EACH pull request return one object per change it makes. Most pull requests make one change; when one also
does something else worth knowing (a fix next to a cleanup, for example), give each its own object.
- "pr": its number.
- "kind": "fixed" (something was broken or slow and works now), "new" (a feature that did not exist),
  "improved" (something that worked gets better), or "internal" (nothing a person using the app could notice:
  tests, docs, CI, build or release scripts, code formatting, refactors, the website).
  A pull request marked "Changes the installed app: NO" is always "internal".
- "was": for fixed/improved, what was wrong, as someone using the app noticed it, with the concrete details from the
  issue (which key, which screen, how slow, which artist). For new, what was missing. For internal, what was wrong for
  the people working on Wax (a flaky test, a failing check). At most two short sentences; the cause only if it fits.
- "now": one short sentence on what is different now. Don't repeat what "was" already said.
- "in_app": for fixed/new/improved, one short plain sentence for the update window inside the app, as what now works
  (e.g. "Apple Music covers on Home are sharp again."). For internal, an empty string.

Write plain, specific, everyday English that describes the app, not the code. Write keyboard shortcuts with their
symbols, like ⌥⌘Q or ⌘A.
Never write issue or pull request numbers, never use Markdown, never write "null".
Output ONLY a JSON object: {{"changes": [ ... ]}}

{chr(10).join(blocks)}
"""


# ---------------------------------------------------------------- render


class WriterError(ValueError):
    pass


def _clean(text) -> str:
    if not isinstance(text, str):
        return ""
    return " ".join(text.split())


def _sentence(text: str) -> str:
    text = text.strip()
    if text and text[-1] not in ".!?":
        text += "."
    return text


def parse_writer(raw: str, facts: dict) -> dict[int, list[dict]]:
    """The writer's answer, checked. Raises WriterError when anything is off."""
    raw = raw.strip()
    # Tolerate a fenced code block around the JSON.
    fenced = re.search(r"\{.*\}", raw, re.DOTALL)
    if not fenced:
        raise WriterError("no JSON object in the writer's answer")
    try:
        data = json.loads(fenced.group(0))
    except json.JSONDecodeError as exc:
        raise WriterError(f"the writer's JSON does not parse: {exc}") from exc
    changes = data.get("changes") if isinstance(data, dict) else None
    if not isinstance(changes, list):
        raise WriterError('the writer\'s JSON has no "changes" list')
    wanted = {pr["number"]: pr for pr in facts["prs"]}
    out: dict[int, list[dict]] = {}
    for c in changes:
        if not isinstance(c, dict):
            raise WriterError("a change is not an object")
        try:
            n = int(c.get("pr"))
        except (TypeError, ValueError) as exc:
            raise WriterError(f"a change has no pull request number: {c!r}") from exc
        if n not in wanted:
            raise WriterError(f"the writer described pull request {n}, which is not in this release")
        kind = c.get("kind")
        if kind not in KINDS:
            raise WriterError(f"pull request {n} has an unknown kind {kind!r}")
        if not wanted[n]["touches_app"]:
            kind = "internal"
        entry = {
            "kind": kind,
            "was": _clean(c.get("was")),
            "now": _clean(c.get("now")),
            "in_app": _clean(c.get("in_app")) if kind != "internal" else "",
        }
        if not entry["now"]:
            raise WriterError(f"pull request {n} has no 'now'")
        for field in ("was", "now"):
            if PROSE_FORBIDDEN.search(entry[field]):
                raise WriterError(f"pull request {n}: {field!r} contains {entry[field]!r}")
        if kind != "internal":
            if not entry["in_app"]:
                raise WriterError(f"pull request {n} has no sentence for the update window")
            if PLAIN_FORBIDDEN.search(entry["in_app"]):
                raise WriterError(
                    f"pull request {n}: the update window text is not plain: {entry['in_app']!r}"
                )
        out.setdefault(n, []).append(entry)
    missing = sorted(set(wanted) - set(out))
    if missing:
        raise WriterError(f"the writer left out pull requests {missing}")
    return out


def fallback(facts: dict) -> dict[int, list[dict]]:
    """Notes from the titles alone, used when the writer failed. Still linked."""
    out = {}
    for pr in facts["prs"]:
        title = _sentence(_clean(pr["title"]))
        kind = "improved" if pr["touches_app"] else "internal"
        out[pr["number"]] = [{"kind": kind, "was": "", "now": title, "in_app": ""}]
    return out


def links(repo: str, pr: dict) -> str:
    parts = [f"[#{i['number']}](https://github.com/{repo}/issues/{i['number']})" for i in pr["issues"]]
    parts.append(f"[#{pr['number']}](https://github.com/{repo}/pull/{pr['number']})")
    return ", ".join(parts)


def markdown(facts: dict, entries: dict[int, list[dict]]) -> str:
    repo = facts["repo"]
    sections = []
    for kind in ORDER:
        rows = []
        for pr, e in _each(facts, entries):
            if e["kind"] != kind:
                continue
            text = " ".join(_sentence(t) for t in (e["was"], e["now"]) if t)
            rows.append(f"- {text} ({links(repo, pr)})")
        if rows:
            sections.append(f"### {HEADINGS[kind]}\n\n" + "\n".join(rows))
    return "\n\n".join(sections) + "\n"


def _each(facts: dict, entries: dict[int, list[dict]]):
    for pr in facts["prs"]:
        for e in entries[pr["number"]]:
            yield pr, e


def plain(facts: dict, entries: dict[int, list[dict]]) -> str:
    """What the update window shows. Empty when nothing can be noticed."""
    rows = []
    for kind in ORDER:
        if kind == "internal":
            continue
        for _, e in _each(facts, entries):
            if e["kind"] == kind and e["in_app"]:
                rows.append("• " + _sentence(e["in_app"]))
    return "\n".join(rows) + ("\n" if rows else "")


def user_visible(facts: dict, entries: dict[int, list[dict]]) -> bool:
    return any(e["kind"] != "internal" for _, e in _each(facts, entries))


def update_changelog(path: Path, version: str, date: str, body: str) -> None:
    """Put the entry for `version` in CHANGELOG.md: replace it if it is there,
    otherwise add it on top, under the file's introduction."""
    text = path.read_text(encoding="utf-8")
    entry = f"## [{version}] - {date}\n\n{body.strip()}\n"
    existing = re.compile(rf"^## \[{re.escape(version)}\][^\n]*\n.*?(?=^## |\Z)", re.MULTILINE | re.DOTALL)
    if existing.search(text):
        text = existing.sub(lambda _: entry + "\n", text, count=1)
    elif "\n## " in text:
        head, rest = text.split("\n## ", 1)
        text = f"{head.rstrip()}\n\n{entry}\n## {rest}"
    else:
        text = f"{text.rstrip()}\n\n{entry}"
    path.write_text(text.rstrip() + "\n", encoding="utf-8")


# ---------------------------------------------------------------- sync-github


def sync_github(repo: str, notes_dir: Path, since: tuple[int, ...]) -> int:
    releases = []
    page = 1
    while True:
        batch = _gh_json(["api", f"repos/{repo}/releases?per_page=100&page={page}"])
        if not batch:
            break
        releases.extend(batch)
        page += 1
    changed = 0
    for rel in releases:
        tag = rel["tag_name"]
        m = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", tag)
        if not m or tuple(int(x) for x in m.groups()) < since:
            continue
        notes = notes_dir / f"{tag}.md"
        if not notes.exists():
            continue
        want = notes.read_text(encoding="utf-8").strip()
        # GitHub may hand the body back with CRLF line ends: compare without them.
        if (rel.get("body") or "").replace("\r\n", "\n").strip() == want:
            continue
        subprocess.check_call(["gh", "release", "edit", tag, "-R", repo, "--notes-file", str(notes)])
        print(f"updated {tag}")
        changed += 1
    print(f"{changed} release(s) updated")
    return 0


# ---------------------------------------------------------------- main


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("gather")
    g.add_argument("--repo", default=REPO)
    g.add_argument("prs", nargs="+", type=int)

    p = sub.add_parser("prompt")
    p.add_argument("facts")

    r = sub.add_parser("render")
    r.add_argument("--facts", required=True)
    r.add_argument("--writer", help="the writer's answer; missing or broken -> notes from the titles")
    r.add_argument("--version", required=True)
    r.add_argument("--date", required=True)
    r.add_argument("--notes-dir", default="docs/release-notes")
    r.add_argument("--changelog", default="CHANGELOG.md")
    r.add_argument("--plain-out", help="where to write the update window's plain text")
    r.add_argument(
        "--history",
        action="store_true",
        help="rewrite an existing release: write the notes even when nothing can be noticed in the app",
    )

    s = sub.add_parser("sync-github")
    s.add_argument("--repo", default=REPO)
    s.add_argument("--notes-dir", default="docs/release-notes")
    s.add_argument("--since", default="0.0.0")

    args = ap.parse_args(argv)

    if args.cmd == "gather":
        json.dump(gather(args.repo, args.prs), sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0
    if args.cmd == "prompt":
        sys.stdout.write(prompt(json.loads(Path(args.facts).read_text(encoding="utf-8"))))
        return 0
    if args.cmd == "sync-github":
        since = tuple(int(x) for x in args.since.split("."))
        return sync_github(args.repo, Path(args.notes_dir), since)

    facts = json.loads(Path(args.facts).read_text(encoding="utf-8"))
    entries = None
    if args.writer and Path(args.writer).exists():
        try:
            entries = parse_writer(Path(args.writer).read_text(encoding="utf-8"), facts)
        except WriterError as exc:
            print(f"WRITER-FALLBACK: {exc}", file=sys.stderr)
    else:
        print("WRITER-FALLBACK: no answer from the writer", file=sys.stderr)
    if entries is None:
        entries = fallback(facts)

    if not args.history and not user_visible(facts, entries):
        print("nothing in this release can be noticed in the app: no update to offer")
        return EXIT_NOTHING_TO_OFFER

    body = markdown(facts, entries)
    notes_dir = Path(args.notes_dir)
    notes_dir.mkdir(parents=True, exist_ok=True)
    (notes_dir / f"v{args.version}.md").write_text(body, encoding="utf-8")
    update_changelog(Path(args.changelog), args.version, args.date, body)
    if args.plain_out:
        text = plain(facts, entries) or "• Small fixes and improvements.\n"
        Path(args.plain_out).write_text(text, encoding="utf-8")
    sys.stdout.write(body)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
