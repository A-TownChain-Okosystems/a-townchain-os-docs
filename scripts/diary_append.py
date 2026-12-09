#!/usr/bin/env python3
# Copyright (c) 2026 Michael Wroblewski / ShivaCore / A-TownChain-Okosystems. All Rights Reserved.
"""Schreibt das Entwickler-Tagebuch aus der GitHub-API fort. Append-only.

Grundsaetze:
- Es wird nichts umgeschrieben und nichts geloescht. Neue Zeilen gehen vor den
  Endmarker des automatischen Blocks.
- Idempotent ohne Zustandsdatei: ein Eintrag wird uebersprungen, wenn seine URL
  bereits im Dokument steht. Ein verlorener Lauf heilt sich beim naechsten.
- Kein Commit, wenn nichts Neues da ist (Exit 0, keine Aenderung an der Datei).
- Die erzaehlenden Monatskapitel bleiben Handarbeit. Dieses Skript schreibt nur
  das Faktengeruest: Commits, gemergte Pull Requests, neue Issues, Releases.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

ORG = os.environ.get("DIARY_ORG", "A-TownChain-Okosystems")
REPO = os.environ.get("DIARY_REPO", f"{ORG}/a-townchain-os-docs")
PATH = os.environ.get("DIARY_PATH", "docs/history/ENTWICKLER-TAGEBUCH.md")
KEY_PREFIX = "k:"
WINDOW_DAYS = int(os.environ.get("DIARY_WINDOW_DAYS", "10"))
# Harte Untergrenze: Ereignisse vor diesem Tag werden nie geschrieben. Sie haelt
# die automatische Fortschreibung aus den bereits erzaehlten Monatskapiteln
# heraus, auch wenn das Abfragefenster weiter zurueckreicht.
NOT_BEFORE = os.environ.get("DIARY_NOT_BEFORE", "")
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""

START = "<!-- auto-diary:start -->"
END = "<!-- auto-diary:end -->"
HEADING = "### Fortschreibung (automatisch)"
OPEN_THREADS = "## Offene Fäden"

MONTHS = {
    1: "Januar", 2: "Februar", 3: "März", 4: "April", 5: "Mai", 6: "Juni",
    7: "Juli", 8: "August", 9: "September", 10: "Oktober", 11: "November",
    12: "Dezember",
}


def now() -> datetime:
    """Testbarer Zeitpunkt: DIARY_NOW im Format YYYY-MM-DD setzt den Tag."""
    override = os.environ.get("DIARY_NOW")
    if override:
        return datetime.fromisoformat(override).replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def key(item: dict) -> str:
    """Stabiler Schluessel eines Ereignisses, steht als Kommentar im Dokument selbst."""
    return f"{KEY_PREFIX}{item['repo']}|{item['kind']}|{item['id']}"


def api(path: str) -> dict | list:
    req = urllib.request.Request(
        "https://api.github.com" + path,
        headers={
            "Authorization": f"token {TOKEN}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "atc-diary-append",
        },
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req) as response:
                return json.loads(response.read().decode() or "{}")
        except urllib.error.HTTPError as error:
            if error.code in (403, 429) and attempt < 3:
                import time

                time.sleep(2 * (attempt + 1))
                continue
            raise
    raise RuntimeError(f"nicht erreichbar: {path}")


def collect(since: datetime) -> list[dict]:
    """Sammelt Ereignisse seit `since`.

    Erhoben werden Commits der Default-Branches, Releases sowie fuenf PR- und
    Issue-Ereignisse: gemergte PRs, neu erstellte PRs, ohne Merge geschlossene
    PRs, neu erstellte Issues und geschlossene Issues. Jedes Element hat
    date, repo, kind, url, text.
    """
    stamp = since.strftime("%Y-%m-%dT%H:%M:%SZ")
    day = since.strftime("%Y-%m-%d")
    items: list[dict] = []

    repos = api(f"/orgs/{ORG}/repos?per_page=100&sort=pushed&direction=desc")
    for repo in repos:
        name = repo["name"]
        if repo.get("archived") or repo.get("pushed_at", "") < stamp:
            continue
        try:
            commits = api(f"/repos/{ORG}/{name}/commits?since={stamp}&per_page=100")
        except urllib.error.HTTPError:
            continue
        for commit in commits:
            meta = commit["commit"]
            items.append(
                {
                    "date": meta["committer"]["date"][:10],
                    "repo": name,
                    "kind": "commit",
                    "url": commit["html_url"],
                    "id": commit["sha"][:8],
                    "text": meta["message"].splitlines()[0][:110],
                }
            )
        try:
            releases = api(f"/repos/{ORG}/{name}/releases?per_page=10")
        except urllib.error.HTTPError:
            releases = []
        for release in releases:
            if (release.get("published_at") or "") < stamp:
                continue
            items.append(
                {
                    "date": release["published_at"][:10],
                    "repo": name,
                    "kind": "release",
                    "url": release["html_url"],
                    "id": release["tag_name"],
                    "text": release.get("name") or release["tag_name"],
                }
            )

    searches = (
        ("pull", f"is:pr merged:>={day}", "closed_at"),
        ("prc", f"is:pr created:>={day}", "created_at"),
        ("prx", f"is:pr closed:>={day}", "closed_at"),
        ("issue", f"is:issue created:>={day}", "created_at"),
        ("issx", f"is:issue closed:>={day}", "closed_at"),
    )
    for kind, query, stamp_field in searches:
        try:
            found = api(f"/search/issues?q=org:{ORG}+{query.replace(' ', '+')}&per_page=100")
        except urllib.error.HTTPError:
            found = {"items": []}
        for entry in found.get("items", []):
            if kind == "prx" and (entry.get("pull_request") or {}).get("merged_at"):
                continue
            when = entry.get(stamp_field) or entry.get("updated_at") or ""
            items.append(
                {
                    "date": when[:10],
                    "repo": entry["repository_url"].rsplit("/", 1)[-1],
                    "kind": kind,
                    "url": entry["html_url"],
                    "id": f"#{entry['number']}",
                    "text": entry["title"][:110],
                }
            )
    return items


def render(items: list[dict], document: str) -> list[str]:
    """Baut Zeilen je Tag und Repository. Bereits vermerkte Ereignisse fallen raus."""
    fresh = [
        item
        for item in items
        if key(item) not in document and (not NOT_BEFORE or item["date"] >= NOT_BEFORE)
    ]
    if not fresh:
        return []

    grouped: dict[tuple[str, str], dict[str, list[dict]]] = {}
    for item in fresh:
        bucket = grouped.setdefault((item["date"], item["repo"]), {})
        bucket.setdefault(item["kind"], []).append(item)

    lines: list[str] = []
    for (date, repo) in sorted(grouped):
        parts: list[str] = []
        bucket = grouped[(date, repo)]

        commits = sorted(bucket.get("commit", []), key=lambda entry: entry["id"])
        if commits:
            shown = ", ".join(f"[`{entry['id']}`]({entry['url']})" for entry in commits[:3])
            more = f" und {len(commits) - 3} weitere" if len(commits) > 3 else ""
            word = "Commit" if len(commits) == 1 else "Commits"
            parts.append(f"{len(commits)} {word}: {shown}{more}")

        created_pulls = sorted(bucket.get("prc", []), key=lambda entry: int(entry["id"][1:]))
        if created_pulls:
            shown = ", ".join(
                f"[{entry['id']}]({entry['url']}) „{entry['text']}“" for entry in created_pulls[:3]
            )
            more = f" und {len(created_pulls) - 3} weitere" if len(created_pulls) > 3 else ""
            word = "neuer PR" if len(created_pulls) == 1 else "neue PRs"
            parts.append(f"{len(created_pulls)} {word}: {shown}{more}")

        for pull in sorted(bucket.get("pull", []), key=lambda entry: int(entry["id"][1:])):
            parts.append(f"gemergt [{pull['id']}]({pull['url']}) „{pull['text']}“")

        dropped = sorted(bucket.get("prx", []), key=lambda entry: int(entry["id"][1:]))
        if dropped:
            shown = ", ".join(f"[{entry['id']}]({entry['url']})" for entry in dropped[:3])
            more = f" und {len(dropped) - 3} weitere" if len(dropped) > 3 else ""
            parts.append(f"verworfen: {shown}{more}")

        issues = sorted(bucket.get("issue", []), key=lambda entry: entry["id"])
        if issues:
            shown = ", ".join(f"[{entry['id']}]({entry['url']}) „{entry['text']}“" for entry in issues[:3])
            more = f" und {len(issues) - 3} weitere" if len(issues) > 3 else ""
            if len(issues) == 1:
                parts.append(f"1 neues Issue: {shown}")
            else:
                parts.append(f"{len(issues)} neue Issues: {shown}{more}")

        closed_issues = sorted(bucket.get("issx", []), key=lambda entry: int(entry["id"][1:]))
        if closed_issues:
            shown = ", ".join(f"[{entry['id']}]({entry['url']})" for entry in closed_issues[:3])
            more = f" und {len(closed_issues) - 3} weitere" if len(closed_issues) > 3 else ""
            word = "geschlossenes Issue" if len(closed_issues) == 1 else "geschlossene Issues"
            parts.append(f"{len(closed_issues)} {word}: {shown}{more}")

        for release in sorted(bucket.get("release", []), key=lambda entry: entry["id"]):
            parts.append(f"Release [{release['id']}]({release['url']})")

        day, month, year = date[8:10], int(date[5:7]), date[:4]
        lines.append(f"- **{day}.{month:02d}.{year}** · `{repo}` · " + " · ".join(parts))
        marks = " ".join(sorted(key(item) for entries in bucket.values() for item in entries))
        lines.append(f"  <!-- auto-diary:seen {marks} -->")
    return lines


def insert(document: str, lines: list[str], newest: str) -> str:
    """Haengt die Zeilen an den automatischen Block des passenden Monatskapitels.

    Maßgeblich ist der Tag des juengsten Ereignisses, nicht der Laufzeitpunkt:
    ein naechtlicher Lauf am 1. um 03:17 soll die Eintraege des Vormonats nicht
    in das neue Kapitel ziehen.
    """
    stamp = datetime.fromisoformat(newest)
    chapter = f"## {MONTHS[stamp.month]} {stamp.year}"

    if END in document:
        head, tail = document.split(END, 1)
        return head + "\n".join(lines) + "\n" + END + tail

    block = [HEADING, "", START, *lines, END, ""]
    anchor = document.find(OPEN_THREADS)
    if anchor == -1:
        return document.rstrip("\n") + "\n\n" + "\n".join(block) + "\n"

    if chapter not in document[:anchor]:
        block = [chapter, "", *block]

    head, tail = document[:anchor], document[anchor:]
    return head.rstrip("\n") + "\n\n" + "\n".join(block) + "\n" + tail


def main() -> int:
    if not TOKEN:
        print("GITHUB_TOKEN fehlt", file=sys.stderr)
        return 1

    try:
        with open(PATH, encoding="utf-8") as handle:
            document = handle.read()
    except FileNotFoundError:
        print(f"{PATH} nicht gefunden", file=sys.stderr)
        return 1

    since = now() - timedelta(days=WINDOW_DAYS)
    try:
        items = collect(since)
    except (urllib.error.HTTPError, RuntimeError) as error:
        print(f"GitHub-Abfrage fehlgeschlagen: {error}", file=sys.stderr)
        return 1

    fresh = [
        item
        for item in items
        if key(item) not in document and (not NOT_BEFORE or item["date"] >= NOT_BEFORE)
    ]
    newest = max((item["date"] for item in fresh), default="")
    lines = render(items, document)
    if not lines:
        print(f"nichts Neues seit {since.date()} ({len(items)} Ereignisse geprüft)")
        return 0

    with open(PATH, "w", encoding="utf-8") as handle:
        handle.write(insert(document, lines, newest))
    print(f"{len(lines)} Zeile(n) ergänzt aus {len(items)} Ereignissen")
    return 0


if __name__ == "__main__":
    sys.exit(main())
