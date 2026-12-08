# Spec — cutover-checklist-validator

**Problem:** go-live checklists are static documents, so infeasible cutover
plans — late dependencies, double-booked owners, rollback decided too late —
are discovered during the cutover instead of at the go/no-go meeting.

**User:** a project or delivery manager running a system cutover who keeps
the plan in a spreadsheet and needs a defensible GO / CONDITIONAL / NO-GO.

**Input:** one CSV, one row per task (id, phase, task, owner, planned start,
duration, dependencies, criticality, status, evidence, point of no return),
plus optional window and rollback-deadline datetimes.

**Output:** a verdict naming exact item IDs, in text or JSON, an optional
Markdown decision report, and CI-friendly exit codes.

## Core features (3)

1. Completeness validation — duplicate/unknown/cyclic dependencies, missing
   owners, invalid fields, blocking items done without evidence.
2. Timeline feasibility — dependency timing, owner double-booking, cutover
   window overruns, rollback deadline vs point of no return.
3. Mechanical verdict — NO-GO on any blocking problem, CONDITIONAL on named
   major conditions, GO otherwise; exit codes and a decision report.

## Out of scope

Executing cutover tasks, Jira/ServiceNow integration, notifications,
real-time collaboration, vendor-specific step libraries.

## Success test

From a clean clone, the fictional clean example returns GO with exit 0 and
the broken example returns NO-GO with exit 1 naming the planted faults, in
under 5 minutes; the full test suite passes.
