"""
The weekly release: open the pull request that merges a hotfix branch into its release line, and
tell the release manager which develop fixes since the last reminder have no backport.

Usage:
    python release.py pr <line>      # open or update the <line>-hotfix into <line> pull request
    python release.py backports      # list the develop fixes since the last reminder with no version-16 backport

Needs GITHUB_REPOSITORY and GH_TOKEN. The backport list posts to the Raven incoming webhook in
RAVEN_WEBHOOK_URL, or prints when it is unset.
"""

import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

from branch_status import BACKPORT, REPO, gh, owner

# The release line whose develop fixes need a backport, and the labels that send a fix there.
BACKPORT_LINE = "version-16"
BACKPORT_LABELS = {f"backport {BACKPORT_LINE}-hotfix", "backport all-hotfixes"}
# Each reminder lists the fixes merged since the last one that ran, as GitHub starts scheduled runs
# hours late at times. A window tied to the release would miss fixes merged between the reminder and
# that day's release. The first run, with no earlier one, looks back a week.
REMINDER_WORKFLOW = "backport-reminder.yml"
FIRST_WINDOW = timedelta(days=7)
# How far back to look for backports: one can be opened before its develop original merges.
BACKPORT_LOOKBACK = timedelta(days=30)
FIX_TITLE = re.compile(r"^fix(\(.+\))?!?:", re.IGNORECASE)
# Mergify's body for a backport it opened.
MERGIFY_BACKPORT = re.compile(r"backport of pull request #(\d+)")
IST = timezone(timedelta(hours=5, minutes=30))


def last_release(line):
	"""The newest published release of this line, such as v16.7.0 for version-16."""
	prefix = f"v{line.removeprefix('version-')}."
	page = 1
	while True:
		releases = gh(f"repos/{REPO}/releases", params={"per_page": 100, "page": page})
		release = next((r for r in releases if r["tag_name"].startswith(prefix)), None)
		if release:
			return release
		if len(releases) < 100:
			sys.exit(f"No {prefix}x release found.")
		page += 1


def search_all(query):
	"""Every search result, page by page, up to the API's limit of 1000."""
	page = 1
	while True:
		items = gh("search/issues", params={"q": query, "per_page": 100, "page": page})["items"]
		yield from items
		if len(items) < 100 or page == 10:
			return
		page += 1


def released_pulls(line, hotfix, compare):
	"""The pull requests merged into the hotfix branch that the release brings to the line."""
	pulls = {}
	for commit in compare["commits"]:
		for pr in gh(f"repos/{REPO}/commits/{commit['sha']}/pulls"):
			if pr["merged_at"] and pr["base"]["ref"] == hotfix and pr["head"]["ref"] != line:
				pulls[pr["number"]] = pr
	return sorted(pulls.values(), key=lambda pr: pr["merged_at"])


def stuck_backports(line, hotfix):
	"""Bot backports into the hotfix branch that are still open, or closed without merging since the
	last release: their fixes miss this release."""
	since = last_release(line)["published_at"]
	query = f"repo:{REPO} is:pr base:{hotfix} author:app/mergify"
	found = [(item, "open") for item in search_all(f"{query} is:open")]
	found += [(item, "closed without merging") for item in search_all(f"{query} is:unmerged closed:>{since}")]
	return sorted(found, key=lambda pair: pair[0]["number"])


def release_body(line, hotfix, compare):
	lines = [f"Weekly release: merges `{hotfix}` into `{line}`."]
	if compare["total_commits"] > len(compare["commits"]):
		lines.append(f"Too many commits ({compare['total_commits']}) to list the pull requests.")
	else:
		pulls = released_pulls(line, hotfix, compare)
		lines.append(f"### Pull requests ({len(pulls)})")
		lines.append("\n".join(f"- #{pr['number']} {pr['title']} by {owner(pr)}" for pr in pulls) or "None.")

	stuck = stuck_backports(line, hotfix)
	lines.append("### Backports not in this release")
	lines.append(
		"\n".join(f"- #{item['number']} {item['title']} ({state})" for item, state in stuck) or "None."
	)
	return "\n\n".join(lines)


def open_release(line):
	"""Open the release pull request, or refresh its body when it is already open. Nothing to release,
	nothing to open."""
	hotfix = f"{line}-hotfix"
	compare = gh(f"repos/{REPO}/compare/{line}...{hotfix}")
	existing = gh(
		f"repos/{REPO}/pulls",
		params={"base": line, "head": f"{REPO.split('/')[0]}:{hotfix}", "state": "open"},
	)
	if not compare["ahead_by"] and not existing:
		print(f"{hotfix} has no commits that {line} lacks: no release.")
		return

	body = release_body(line, hotfix, compare)
	if existing:
		pr = gh(f"repos/{REPO}/pulls/{existing[0]['number']}", method="PATCH", body={"body": body})
		print(f"Release pull request already open, body refreshed: {pr['html_url']}")
		return
	pr = gh(
		f"repos/{REPO}/pulls",
		method="POST",
		body={"title": f"chore: merge '{hotfix}' into '{line}'", "head": hotfix, "base": line, "body": body},
	)
	print(f"Release pull request opened: {pr['html_url']}")


def backported_numbers(hotfix, since):
	"""The develop pull requests that a recent pull request into the hotfix branch says it backports."""
	numbers = set()
	for item in search_all(f"repo:{REPO} is:pr base:{hotfix} updated:>{since:%Y-%m-%dT%H:%M:%SZ}"):
		numbers.update(int(n) for n in BACKPORT.findall(item["title"]))
		numbers.update(int(n) for n in MERGIFY_BACKPORT.findall(item["body"] or ""))
		# A hand backport names the original in its title, such as "fix: ... (#3485)".
		numbers.update(int(n) for n in re.findall(r"#(\d+)", item["title"]))
	return numbers


def unbackported_fixes(since):
	"""Develop fixes merged since then that no label or hotfix pull request sends to the release line.
	Bot pull requests are left out: a fix a bot merged into develop came from a hotfix branch."""
	backported = backported_numbers(f"{BACKPORT_LINE}-hotfix", since - BACKPORT_LOOKBACK)
	fixes = []
	query = f"repo:{REPO} is:pr is:merged base:develop merged:>{since:%Y-%m-%dT%H:%M:%SZ}"
	for item in search_all(query):
		labels = {label["name"] for label in item["labels"]}
		if (
			FIX_TITLE.match(item["title"])
			and item["user"]["type"] != "Bot"
			and item["number"] not in backported
			and not labels & BACKPORT_LABELS
		):
			fixes.append(item)
	return sorted(fixes, key=lambda item: item["number"])


def reminder_start():
	"""When the last successful scheduled reminder started, other than this run. A run started by hand
	is a preview: it moves no window, so its fixes still reach the next Wednesday's list."""
	runs = gh(
		f"repos/{REPO}/actions/workflows/{REMINDER_WORKFLOW}/runs",
		params={"status": "success", "event": "schedule", "branch": "develop", "per_page": 10},
	)["workflow_runs"]
	this_run = int(os.environ.get("GITHUB_RUN_ID") or 0)
	last = next((run for run in runs if run["id"] != this_run), None)
	if not last:
		return datetime.now(timezone.utc) - FIRST_WINDOW
	return datetime.fromisoformat(last["run_started_at"].replace("Z", "+00:00"))


def backport_message():
	start = reminder_start()
	fixes = unbackported_fixes(start)
	since = f"{start.astimezone(IST):%d %b, %H:%M} IST"
	if not fixes:
		return f"Every fix merged on develop since {since} has a backport."
	listed = "\n".join(
		f"- [#{item['number']} {item['title']}]({item['html_url']}) by {item['user']['login']}"
		for item in fixes
	)
	count = "1 fix merged on develop" if len(fixes) == 1 else f"{len(fixes)} fixes merged on develop"
	verb = "has" if len(fixes) == 1 else "have"
	return (
		f"**{count} since {since} {verb} no backport.** "
		f"Add the `backport {BACKPORT_LINE}-hotfix` label to the ones {BACKPORT_LINE} needs.\n\n{listed}"
	)


def send_backports():
	message = backport_message()
	webhook = os.environ.get("RAVEN_WEBHOOK_URL")
	if not webhook:
		print(message)
		return
	request = urllib.request.Request(
		webhook,
		data=json.dumps({"content": message}).encode(),
		method="POST",
		# frappe.io's proxy refuses urllib's default User-Agent with a 403.
		headers={"Content-Type": "application/json", "User-Agent": "frappe-lms-release"},
	)
	with urllib.request.urlopen(request, timeout=30):
		print("Backport list sent to Raven.")


if __name__ == "__main__":
	if sys.argv[1:2] == ["pr"] and len(sys.argv) == 3:
		open_release(sys.argv[2])
	elif sys.argv[1:] == ["backports"]:
		send_backports()
	else:
		sys.exit(__doc__)
