"""Manage one refresh incident. No API requests in dry-run mode."""

import argparse
from datetime import date
import json
import os
from pathlib import Path
import re
import subprocess

LABEL = "refresh-incident"
TITLE = "Weekly aviation data refresh failed"
STAGES = (
    "checkout",
    "python",
    "uv",
    "install",
    "cache",
    "extract",
    "download",
    "pack",
    "save",
    "clean",
    "tests",
    "validate",
    "charts",
    "noida",
    "explore",
    "push",
    "pages",
)


def decide(outcomes, open_issue, last_publish_date, today):
    def state(key):
        raw = outcomes.get(key, "")
        return raw.get("outcome") if isinstance(raw, dict) else raw

    timeout = str(outcomes.get("timed_out", "")).lower() == "true"
    failed = next(
        (
            k
            for k in STAGES
            if state(k) in ("failure", "cancelled", "timed_out")
            or (k == "download" and timeout)
        ),
        None,
    )
    if not failed and outcomes.get("result") in ("failure", "cancelled"):
        failed = "update"
    healthy = all(
        state(k) == "success" for k in ("tests", "validate", "charts", "push", "pages")
    )
    if not failed and not healthy:
        if not outcomes.get("result"):
            return "none", ""
        failed = "incomplete run"
    if not failed and str(outcomes.get("published", "true")).lower() != "true":
        failed = "publication unconfirmed"
    stale = last_publish_date and (today - last_publish_date).days >= 45
    note = (
        "\n\nLast repository commit was at least 45 days ago. Check the weekly schedule before day 60."
        if stale
        else ""
    )
    url = outcomes.get("url", "")
    if not failed:
        return (
            "close" if open_issue else "none"
        ), f"Checks and publication succeeded on {today}. {url}" + note
    periods = sorted(
        set(re.findall(r"\b20\d\d(?:-\d{2}|Q[1-4])\b", outcomes.get("log", "")))
    )
    stage = "download timeout" if failed == "download" and timeout else failed
    row = f"| {today} | {stage} | {', '.join(periods[:25]) or '—'} | [diagnostics]({url}) |"
    return ("append" if open_issue else "create"), row + note


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True).strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--open", action="store_true", help="simulate an open issue for dry runs"
    )
    args = parser.parse_args()
    outcomes = json.loads(os.getenv("OUTCOMES", "{}") or "{}")
    outcomes.update(
        timed_out=os.getenv("TIMED_OUT", outcomes.get("timed_out", "false")),
        result=os.getenv("RESULT", outcomes.get("result", "")),
        published=os.getenv("PUBLISHED", outcomes.get("published", "true")),
        url=os.getenv("RUN_URL", ""),
    )
    failed_logs = [
        Path("logs") / (stage + ".log")
        for stage in STAGES
        if outcomes.get(stage) == "failure"
    ]
    outcomes["log"] = "\n".join(
        path.read_text(errors="replace")[-12000:]
        for path in failed_logs
        if path.is_file()
    )
    issues = (
        []
        if args.dry_run
        else json.loads(
            gh(
                "issue",
                "list",
                "--label",
                LABEL,
                "--state",
                "open",
                "--json",
                "number,body",
            )
        )
    )
    last = subprocess.check_output(
        ["git", "log", "-1", "--format=%cs"], text=True
    ).strip()
    action, message = decide(
        outcomes,
        bool(issues) or (args.dry_run and args.open),
        date.fromisoformat(last),
        date.today(),
    )
    print(action, message)
    if args.dry_run or action == "none":
        return 0
    if action == "close":
        gh("issue", "close", str(issues[0]["number"]), "--comment", message)
        return 0
    header = "The refresh or deployment could not be verified. See diagnostics in each workflow run.\n\n| Date | Stage | Periods | Run |\n| --- | --- | --- | --- |"
    if action == "create":
        gh("label", "create", LABEL, "--color", "B43B37", "--force")
        url = gh(
            "issue",
            "create",
            "--title",
            TITLE,
            "--label",
            LABEL,
            "--body",
            header + "\n" + message.splitlines()[0],
        )
        number = url.rsplit("/", 1)[1]
    else:
        issue = issues[0]
        number = str(issue["number"])
        gh(
            "issue",
            "edit",
            number,
            "--body",
            issue["body"].rstrip() + "\n" + message.splitlines()[0],
        )
    gh("issue", "comment", number, "--body", header + "\n" + message)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
