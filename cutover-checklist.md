# Cutover checklist — blank template guide

Copy `cutover-checklist.csv`, add one row per task, and run the validator at
the go/no-go meeting. This guide explains each column and the meeting routine.

## Columns

- **id** — short unique ID (`C-01`, `C-02`, …). Dependencies refer to these,
  so never reuse an ID for a different task.
- **phase** — `pre_go_live` (readiness, must be done before the decision),
  `cutover` (the timed runbook inside the window), or `post_go_live`
  (hypercare and confirmation).
- **task** — one action per row. If a step needs two owners, it is two rows.
- **owner** — one named person who answers for the step. A team name is not
  an owner; the validator also uses this to catch double-booking.
- **planned_start** — ISO datetime, for example `2027-02-13T22:10`. Use one
  timezone for the whole plan and say which in your change record.
- **duration_min** — honest planned minutes, including waiting and checking,
  not just typing time.
- **depends_on** — IDs that must finish before this task starts, separated
  by `;`. Leave blank if the task can start on time alone.
- **criticality** — `blocking` (no GO without it), `major` (open items make the
  verdict CONDITIONAL, as named conditions), or `minor` (its status alone
  never gates the decision).
- **status** — `not_started`, `in_progress`, `done`, `failed`, `blocked`,
  or `skipped`. At the decision meeting, cutover tasks are normally
  `not_started`; pre-go-live blocking items must be `done`.
- **evidence** — for every done blocking item, how a sceptic can verify it:
  a link, a log excerpt, a reconciliation total. "Done" with no evidence is
  a NO-GO.
- **point_of_no_return** — `yes` on exactly one task: the step after which
  rollback stops being possible (for example, the data migration). Your
  rollback decision deadline must be no later than that task's start.

## The go/no-go routine (15 minutes)

1. Freeze the checklist. No edits during the meeting except status updates.
2. Run the validator with `--window-start`, `--window-end`,
   `--rollback-decision-by`, and `--report decision-report.md`.
3. Read the verdict aloud. NO-GO means fix the named items or postpone —
   do not argue with arithmetic.
4. For CONDITIONAL, name who accepts each condition and by when. Write it
   in the decision report before anyone leaves.
5. Attach the checklist CSV and the decision report to the change record.

## Worked example

`examples/clean-cutover.csv` is a fictional bookstore checkout migration
(Project Harbour) that returns GO. `examples/broken-cutover.csv` is a shortened
version of the same plan (7 of its 11 rows) with planted faults — a late dependency, a double-booked owner, a
rollback deadline after the point of no return, and a blocking item done
with no evidence — and returns NO-GO naming each one.
