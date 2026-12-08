#!/usr/bin/env python3
"""Cutover checklist validator: turn a cutover CSV into a GO / CONDITIONAL / NO-GO verdict.

Standard library only. Reads one CSV, checks completeness, timed-runbook
feasibility (dependencies, owner double-booking, window, rollback deadline),
and prints a mechanical go/no-go decision naming the exact item IDs.
"""
import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

COLUMNS = ["id", "phase", "task", "owner", "planned_start", "duration_min",
           "depends_on", "criticality", "status", "evidence", "point_of_no_return"]
PHASES = {"pre_go_live", "cutover", "post_go_live"}
CRITICALITIES = {"blocking", "major", "minor"}
STATUSES = {"not_started", "in_progress", "done", "failed", "blocked", "skipped"}
YES = {"yes", "y", "true", "1"}
NO = {"no", "n", "false", "0", ""}


def parse_time(value):
    """Parse an ISO datetime; accept a trailing Z. Return None if invalid."""
    text = (value or "").strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        from datetime import timezone
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


class Issue:
    def __init__(self, severity, code, message, item_id=""):
        self.severity = severity  # "error" (forces NO-GO) or "condition"
        self.code = code
        self.message = message
        self.item_id = item_id

    def as_dict(self):
        return {"severity": self.severity, "code": self.code,
                "id": self.item_id, "message": self.message}


def load_rows(path):
    """Return (rows, fatal_message). Rows are dicts with stripped values."""
    p = Path(path)
    if not p.exists():
        return None, "file not found: %s" % path
    if p.is_dir():
        return None, "path is a folder, not a CSV file: %s" % path
    try:
        text = p.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        return None, "could not read %s: %s" % (path, exc)
    if not text.strip():
        return None, "file is empty: %s" % path
    reader = csv.DictReader(text.splitlines())
    if reader.fieldnames is None:
        return None, "no header row in %s" % path
    header = [(h or "").strip() for h in reader.fieldnames]
    missing = [c for c in COLUMNS if c not in header]
    if missing:
        return None, "missing column(s): %s (expected: %s)" % (
            ", ".join(missing), ", ".join(COLUMNS))
    rows = []
    for raw in reader:
        row = {c: (raw.get(c) or "").strip() for c in COLUMNS}
        if not any(row.values()):
            continue
        rows.append(row)
    return rows, None


def validate(rows, window_start=None, window_end=None, rollback_by=None):
    """Validate parsed rows. Return (verdict, issues, summary)."""
    issues = []

    def error(code, message, item_id=""):
        issues.append(Issue("error", code, message, item_id))

    def condition(code, message, item_id=""):
        issues.append(Issue("condition", code, message, item_id))

    if not rows:
        error("no_tasks", "checklist has no task rows; an empty plan cannot be a GO")
        return "NO-GO", issues, {"tasks": 0, "blocking": 0, "major": 0,
                                 "minor": 0, "errors": 1, "conditions": 0}

    by_id = {}
    for row in rows:
        rid = row["id"]
        if not rid:
            error("missing_id", "a row has no id (task: %r)" % (row["task"] or "?"))
            continue
        if rid in by_id:
            error("duplicate_id", "%s: duplicate id" % rid, rid)
            continue
        by_id[rid] = row

    # Per-row field checks; collect parsed timing for feasible rows.
    start, end = {}, {}
    for rid, row in by_id.items():
        if not row["task"]:
            error("missing_task", "%s: task description is empty" % rid, rid)
        if not row["owner"]:
            error("missing_owner", "%s: no owner named" % rid, rid)
        if row["phase"] not in PHASES:
            error("invalid_phase", "%s: phase %r is not one of %s"
                  % (rid, row["phase"], "/".join(sorted(PHASES))), rid)
        if row["criticality"] not in CRITICALITIES:
            error("invalid_criticality", "%s: criticality %r is not blocking/major/minor"
                  % (rid, row["criticality"]), rid)
        if row["status"] not in STATUSES:
            error("invalid_status", "%s: status %r is not one of %s"
                  % (rid, row["status"], "/".join(sorted(STATUSES))), rid)
        ponr = row["point_of_no_return"].lower()
        if ponr not in YES | NO:
            error("invalid_point_of_no_return",
                  "%s: point_of_no_return %r is not yes/no" % (rid, row["point_of_no_return"]), rid)
        t = parse_time(row["planned_start"])
        if t is None:
            error("invalid_start", "%s: planned_start %r is not an ISO datetime "
                  "(for example 2027-02-13T22:00)" % (rid, row["planned_start"]), rid)
        try:
            duration = int(row["duration_min"])
            if duration <= 0:
                raise ValueError
        except ValueError:
            duration = None
            error("invalid_duration", "%s: duration_min %r is not a positive whole number"
                  % (rid, row["duration_min"]), rid)
        if t is not None and duration is not None:
            start[rid] = t
            end[rid] = t + timedelta(minutes=duration)

    # Dependencies: unknown, self, cycles, timing.
    deps = {}
    for rid, row in by_id.items():
        listed = [d.strip() for d in row["depends_on"].split(";") if d.strip()]
        deps[rid] = listed
        for dep in listed:
            if dep == rid:
                error("self_dependency", "%s: depends on itself" % rid, rid)
            elif dep not in by_id:
                error("unknown_dependency", "%s: depends on unknown id %s" % (rid, dep), rid)
            elif dep in end and rid in start and end[dep] > start[rid]:
                error("dependency_late",
                      "%s: starts %s but dependency %s does not finish until %s"
                      % (rid, start[rid].isoformat(timespec="minutes"), dep,
                         end[dep].isoformat(timespec="minutes")), rid)

    # Cycle detection (iterative DFS over known deps).
    WHITE, GREY, BLACK = 0, 1, 2
    colour = {rid: WHITE for rid in by_id}
    reported_cycles = set()
    for root in by_id:
        if colour[root] != WHITE:
            continue
        stack = [(root, iter([d for d in deps[root] if d in by_id]))]
        path = [root]
        colour[root] = GREY
        while stack:
            node, it = stack[-1]
            advanced = False
            for dep in it:
                if colour[dep] == GREY:
                    cycle = tuple(sorted(path[path.index(dep):]))
                    if cycle not in reported_cycles:
                        reported_cycles.add(cycle)
                        error("dependency_cycle",
                              "dependency cycle involving: %s" % ", ".join(cycle), dep)
                elif colour[dep] == WHITE:
                    colour[dep] = GREY
                    path.append(dep)
                    stack.append((dep, iter([d for d in deps[dep] if d in by_id])))
                    advanced = True
                    break
            if not advanced:
                colour[node] = BLACK
                stack.pop()
                path.pop()

    # Owner double-booking: overlapping windows for the same owner.
    by_owner = defaultdict(list)
    for rid, row in by_id.items():
        if rid in start and row["owner"] and row["status"] != "skipped":
            by_owner[row["owner"].lower()].append(rid)
    for owner, ids in by_owner.items():
        ordered = sorted(ids, key=lambda r: (start[r], r))
        for i, a in enumerate(ordered):
            for b in ordered[i + 1:]:
                if start[b] >= end[a]:
                    break
                error("owner_double_booked",
                      "%s and %s: owner %s is double-booked (%s-%s overlaps %s-%s)"
                      % (a, b, by_id[a]["owner"],
                         start[a].isoformat(timespec="minutes"),
                         end[a].isoformat(timespec="minutes"),
                         start[b].isoformat(timespec="minutes"),
                         end[b].isoformat(timespec="minutes")), a)

    # Cutover window.
    for rid in by_id:
        if rid not in start or by_id[rid]["phase"] != "cutover":
            continue
        if window_start is not None and start[rid] < window_start:
            error("before_window", "%s: starts %s, before the cutover window opens %s"
                  % (rid, start[rid].isoformat(timespec="minutes"),
                     window_start.isoformat(timespec="minutes")), rid)
        if window_end is not None and end[rid] > window_end:
            error("after_window", "%s: finishes %s, after the cutover window closes %s"
                  % (rid, end[rid].isoformat(timespec="minutes"),
                     window_end.isoformat(timespec="minutes")), rid)

    # Point of no return + rollback decision deadline.
    ponr_ids = [r for r, row in by_id.items()
                if row["point_of_no_return"].lower() in YES]
    if not ponr_ids:
        condition("no_point_of_no_return",
                  "no task is marked point_of_no_return=yes; name the step after "
                  "which rollback is no longer possible")
    elif len(ponr_ids) > 1:
        error("multiple_points_of_no_return",
              "more than one point_of_no_return=yes: %s" % ", ".join(sorted(ponr_ids)))
    elif rollback_by is None:
        condition("no_rollback_deadline",
                  "%s is the point of no return but no --rollback-decision-by was given"
                  % ponr_ids[0], ponr_ids[0])
    elif ponr_ids[0] in start and rollback_by > start[ponr_ids[0]]:
        error("rollback_too_late",
              "rollback decision deadline %s is after %s (point of no return) starts %s"
              % (rollback_by.isoformat(timespec="minutes"), ponr_ids[0],
                 start[ponr_ids[0]].isoformat(timespec="minutes")), ponr_ids[0])

    # Readiness: pre-go-live items must be done; failed/blocked/skipped rules.
    for rid, row in by_id.items():
        crit, status, phase = row["criticality"], row["status"], row["phase"]
        if status == "done" and crit == "blocking" and not row["evidence"]:
            error("done_without_evidence",
                  "%s: blocking item marked done with no evidence" % rid, rid)
        elif status == "done" and crit == "major" and not row["evidence"]:
            condition("done_without_evidence",
                      "%s: major item marked done with no evidence" % rid, rid)
        if status in ("failed", "blocked"):
            if crit == "blocking":
                error("blocking_not_ready", "%s: blocking item is %s" % (rid, status), rid)
            elif crit == "major":
                condition("major_not_ready", "%s: major item is %s" % (rid, status), rid)
        elif status == "skipped":
            if crit == "blocking":
                error("blocking_skipped", "%s: blocking item is skipped" % rid, rid)
            elif crit == "major":
                condition("major_skipped", "%s: major item is skipped" % rid, rid)
        elif phase == "pre_go_live" and status != "done":
            if crit == "blocking":
                error("blocking_not_ready",
                      "%s: blocking pre-go-live item is %s, not done" % (rid, status), rid)
            elif crit == "major":
                condition("major_not_ready",
                          "%s: major pre-go-live item is %s, not done (owner: %s)"
                          % (rid, status, row["owner"] or "unnamed"), rid)

    errors = [i for i in issues if i.severity == "error"]
    conditions = [i for i in issues if i.severity == "condition"]
    verdict = "NO-GO" if errors else ("CONDITIONAL" if conditions else "GO")
    summary = {
        "tasks": len(by_id),
        "blocking": sum(1 for r in by_id.values() if r["criticality"] == "blocking"),
        "major": sum(1 for r in by_id.values() if r["criticality"] == "major"),
        "minor": sum(1 for r in by_id.values() if r["criticality"] == "minor"),
        "errors": len(errors),
        "conditions": len(conditions),
    }
    if start:
        summary["plan_start"] = min(start.values()).isoformat(timespec="minutes")
        summary["plan_finish"] = max(end.values()).isoformat(timespec="minutes")
    return verdict, issues, summary


def render_text(verdict, issues, summary):
    lines = ["Verdict: %s" % verdict,
             "Tasks: %(tasks)d (blocking %(blocking)d, major %(major)d, minor %(minor)d)"
             % summary]
    if "plan_start" in summary:
        lines.append("Plan: %s to %s" % (summary["plan_start"], summary["plan_finish"]))
    errors = [i for i in issues if i.severity == "error"]
    conditions = [i for i in issues if i.severity == "condition"]
    if errors:
        lines.append("")
        lines.append("Blocking problems (%d):" % len(errors))
        lines += ["  - " + i.message for i in errors]
    if conditions:
        lines.append("")
        lines.append("Conditions (%d):" % len(conditions))
        lines += ["  - " + i.message for i in conditions]
    if not issues:
        lines.append("No problems found. Every blocking pre-go-live item is done "
                     "with evidence, the timeline is feasible, and rollback is "
                     "still possible before the point of no return.")
    return "\n".join(lines)


def render_report(verdict, issues, summary, source):
    lines = ["# Go / no-go decision report", "",
             "- Source checklist: `%s`" % source,
             "- Verdict: **%s**" % verdict,
             "- Tasks: %(tasks)d (blocking %(blocking)d, major %(major)d, minor %(minor)d)"
             % summary]
    if "plan_start" in summary:
        lines.append("- Plan window: %s to %s" % (summary["plan_start"], summary["plan_finish"]))
    for title, severity in (("Blocking problems", "error"), ("Conditions", "condition")):
        group = [i for i in issues if i.severity == severity]
        lines += ["", "## %s (%d)" % (title, len(group)), ""]
        lines += (["- " + i.message for i in group] if group else ["- None."])
    lines += ["", "Generated by cutover-checklist-validator. "
              "The verdict is mechanical: it checks the plan as written, "
              "not whether the work itself was done well.", ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="cutover-check",
        description="Validate a cutover / go-live checklist CSV and print a "
                    "GO / CONDITIONAL / NO-GO verdict.")
    parser.add_argument("csv", help="path to the checklist CSV")
    parser.add_argument("--window-start", metavar="DATETIME",
                        help="cutover window opens, ISO datetime (2027-02-13T22:00)")
    parser.add_argument("--window-end", metavar="DATETIME",
                        help="cutover window closes, ISO datetime")
    parser.add_argument("--rollback-decision-by", metavar="DATETIME",
                        help="latest time the rollback decision can be taken")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    parser.add_argument("--report", metavar="FILE",
                        help="also write a Markdown decision report to FILE")
    parser.add_argument("--fail-on-conditional", action="store_true",
                        help="exit 1 on CONDITIONAL as well as NO-GO")
    args = parser.parse_args(argv)

    times = {}
    for flag, value in (("--window-start", args.window_start),
                        ("--window-end", args.window_end),
                        ("--rollback-decision-by", args.rollback_decision_by)):
        if value is not None:
            parsed = parse_time(value)
            if parsed is None:
                parser.error("%s %r is not an ISO datetime" % (flag, value))
            times[flag] = parsed
    if ("--window-start" in times and "--window-end" in times
            and times["--window-end"] <= times["--window-start"]):
        parser.error("--window-end must be after --window-start")

    rows, fatal = load_rows(args.csv)
    if fatal:
        if args.json:
            print(json.dumps({"verdict": "ERROR", "error": fatal}, indent=2))
        else:
            print("Error: " + fatal, file=sys.stderr)
        return 2

    verdict, issues, summary = validate(
        rows,
        window_start=times.get("--window-start"),
        window_end=times.get("--window-end"),
        rollback_by=times.get("--rollback-decision-by"))

    if args.report:
        try:
            Path(args.report).write_text(
                render_report(verdict, issues, summary, args.csv), encoding="utf-8")
        except OSError as exc:
            print("Error: could not write report %s: %s" % (args.report, exc),
                  file=sys.stderr)
            return 2

    if args.json:
        print(json.dumps({
            "verdict": verdict,
            "summary": summary,
            "issues": [i.as_dict() for i in issues],
        }, indent=2))
    else:
        print(render_text(verdict, issues, summary))

    if verdict == "NO-GO":
        return 1
    if verdict == "CONDITIONAL" and args.fail_on_conditional:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
