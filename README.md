# Cutover Checklist Template — Go-Live Readiness Validator

A free cutover checklist template and go-live checklist template (CSV + Markdown) with a validator that turns your plan into a mechanical **GO / CONDITIONAL / NO-GO** verdict — owners, timing, dependencies, double-booking, evidence, and whether rollback is still possible before the point of no return. No sign-up, nothing to install beyond Python 3.

Most go-live checklists are documents you read. This one is a plan you can check: fill in one CSV row per task, run one command, and the validator names the exact item IDs that make the plan infeasible — a dependency that finishes after its successor starts, one owner booked on two overlapping tasks, a blocking item marked done with no evidence, a rollback decision scheduled after the step that makes rollback impossible.

The example is fictional — Project Harbour, a bookstore checkout migration — so you can see a finished plan and a deliberately broken one before you write your own.

## Quickstart — value in 5 minutes

```sh
git clone https://github.com/toukirtasnim/cutover-checklist-validator.git
cd cutover-checklist-validator
chmod +x cutover-check   # optional: enables ./cutover-check
python3 cutover_check.py examples/clean-cutover.csv \
  --window-start 2027-02-13T22:00 --window-end 2027-02-14T02:00 \
  --rollback-decision-by 2027-02-13T22:10
```

Output:

```text
Verdict: GO
Tasks: 11 (blocking 7, major 3, minor 1)
Plan: 2027-02-13T18:00 to 2027-02-14T01:45
No problems found. Every blocking pre-go-live item is done with evidence, the timeline is feasible, and rollback is still possible before the point of no return.
```

Exit code 0. Now the deliberately broken plan:

```sh
python3 cutover_check.py examples/broken-cutover.csv \
  --window-start 2027-02-13T22:00 --window-end 2027-02-14T02:00 \
  --rollback-decision-by 2027-02-13T23:00
```

```text
Verdict: NO-GO
Tasks: 7 (blocking 6, major 1, minor 0)
Plan: 2027-02-13T18:00 to 2027-02-14T00:10

Blocking problems (4):
  - C-07: starts 2027-02-13T22:40 but dependency C-06 does not finish until 2027-02-13T23:10
  - C-06 and C-07: owner Daniel Reyes is double-booked (2027-02-13T22:10-2027-02-13T23:10 overlaps 2027-02-13T22:40-2027-02-13T23:10)
  - rollback decision deadline 2027-02-13T23:00 is after C-06 (point of no return) starts 2027-02-13T22:10
  - C-01: blocking item marked done with no evidence

Conditions (1):
  - C-03: major pre-go-live item is not_started, not done (owner: Sofia Marchetti)
```

Exit code 1. Or run both: `sh examples/demo.sh`.

## Make it yours

1. Copy `cutover-checklist.csv` (blank, header only) and add one row per task — or copy `examples/clean-cutover.csv` and replace its rows, faster if you want a worked starting point. `cutover-checklist.md` explains every column.
2. Mark exactly one task `point_of_no_return=yes` — the step after which rollback stops being possible.
3. At the go/no-go meeting, run the validator with your window and rollback deadline. Fix every blocking problem it names, or record the decision as NO-GO.

```sh
python3 cutover_check.py my-cutover.csv \
  --window-start 2027-02-13T22:00 --window-end 2027-02-14T02:00 \
  --rollback-decision-by 2027-02-13T22:10 \
  --report decision-report.md
```

`--report` writes a Markdown decision report you can attach to the change record. `--json` prints machine-readable output for scripts and CI. `--fail-on-conditional` makes CONDITIONAL exit 1 as well.

## The checklist — 11 columns

| Column | What to write |
|---|---|
| `id` | Short unique ID, for example `C-06`. Dependencies refer to these. |
| `phase` | `pre_go_live`, `cutover`, or `post_go_live`. |
| `task` | The step, in one line, as an action. |
| `owner` | One named person. Never blank, never a team. |
| `planned_start` | ISO datetime, for example `2027-02-13T22:10`. |
| `duration_min` | Planned duration in whole minutes, greater than zero. |
| `depends_on` | IDs that must finish first, separated by `;` — or blank. |
| `criticality` | `blocking`, `major`, or `minor`. |
| `status` | `not_started`, `in_progress`, `done`, `failed`, `blocked`, or `skipped`. |
| `evidence` | How anyone can verify a done item: a link, a log line, a test result. |
| `point_of_no_return` | `yes` on exactly one task; `no` everywhere else. |

## How the verdict works

- **NO-GO** — any blocking problem: a blocking pre-go-live item not done; a blocking item in any phase failed, blocked, skipped, or done without evidence; a missing or duplicate id, missing task or owner, or an invalid phase, criticality, status, planned_start, duration_min, or point_of_no_return; an unknown, self, or cyclic dependency; a dependency finishing after its successor starts; an owner double-booked; a cutover task outside the window; more than one point of no return; or a rollback decision deadline after the point of no return starts.
- **CONDITIONAL** — no blocking problems, but conditions remain: a major pre-go-live item not done; a major item in any phase failed, blocked, skipped, or done without evidence; no point of no return marked; or, with one marked, no rollback deadline given. Conditions name the item where one applies, and a major pre-go-live item that is not done also names its owner, so the meeting accepts each condition knowingly or fixes it.
- **GO** — no problems and no conditions.

Cutover and post-go-live tasks are expected to be `not_started` at the decision meeting — the verdict judges readiness and feasibility, not whether future work is already done. The window check applies to `cutover`-phase tasks only, so pre-go-live preparation can sit earlier in the day. A rollback deadline exactly at the point-of-no-return start is allowed; after it is not.

Exit codes: `0` for GO (and CONDITIONAL, unless `--fail-on-conditional`), `1` for NO-GO, `2` for a missing, empty, or unreadable file or bad arguments. An empty checklist (header only) is a NO-GO, never a silent pass.

## Files

- `cutover-checklist.csv` — blank template, header only. Start here.
- `cutover-checklist.md` — column guide and how to run the go/no-go meeting.
- `examples/clean-cutover.csv` — the fictional Project Harbour plan; returns GO.
- `examples/broken-cutover.csv` — a shortened version of the same plan (7 of its 11 rows) with planted faults; returns NO-GO naming 4 blocking problems and 1 condition.
- `examples/demo.sh` — runs both examples in order.
- `cutover_check.py` and `cutover-check` — the validator and its wrapper. Python 3 standard library only.
- `tests/test_cutover_check.py` — the validator's own test suite.
- `SPEC.md` — the one-page product spec: problem, features, out of scope.

## Run the tests

```sh
python3 -m unittest discover -s tests -v
```

## FAQ

**Is this a go-live checklist or a cutover runbook?**
Both, in one file: `pre_go_live` rows are the readiness checklist, `cutover` rows are the timed runbook, `post_go_live` rows are hypercare. The validator checks all three together, which is where plans usually break — at the seams.

**Why a CSV instead of Excel or a web form?**
A CSV opens in Excel, Google Sheets, and any text editor, diffs cleanly in git, and needs no account. Your plan stays in your repo next to the change record.

**What does CONDITIONAL mean in the meeting?**
Go, with the conditions named in the output. If the room will not accept a condition, it is a NO-GO until fixed — the tool reports, people decide.

**Can I use it in CI?**
Yes. `--json` for parsing, exit code 1 on NO-GO, and `--fail-on-conditional` if your pipeline should stop on conditions too.

**Does it execute the cutover?**
No. It checks the plan as written. It cannot tell whether the backup really restored — only whether someone recorded evidence that it did.

## What this does not do

- It does not run tasks, send notifications, or integrate with Jira or ServiceNow.
- It does not judge whether durations are realistic — only whether the arithmetic works.
- It ships no vendor-specific ERP or telecom step library; the example is fictional and generic on purpose. Use your own steps, and keep real project data out of any public copy.

## License

MIT — see `LICENSE`.
