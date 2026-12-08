import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import cutover_check as cc

HEADER = ",".join(cc.COLUMNS)
ARGS = ["--window-start", "2027-02-13T22:00", "--window-end", "2027-02-14T02:00",
        "--rollback-decision-by", "2027-02-13T22:10"]


def row(**kw):
    base = dict(id="C-01", phase="pre_go_live", task="Freeze code", owner="Amara Osei",
                planned_start="2027-02-13T18:00", duration_min="30", depends_on="",
                criticality="blocking", status="done", evidence="Tag recorded",
                point_of_no_return="no")
    base.update(kw)
    return base


def ponr_row(**kw):
    base = dict(id="C-02", phase="cutover", task="Migrate data", owner="Daniel Reyes",
                planned_start="2027-02-13T22:10", duration_min="60", depends_on="C-01",
                criticality="blocking", status="not_started", evidence="",
                point_of_no_return="yes")
    base.update(kw)
    return base


def verdict(rows, **kw):
    kw.setdefault("rollback_by", cc.parse_time("2027-02-13T22:10"))
    return cc.validate(rows, **kw)


def codes(issues):
    return [i.code for i in issues]


class TestVerdicts(unittest.TestCase):
    def test_clean_plan_is_go(self):
        v, issues, summary = verdict([row(), ponr_row()])
        self.assertEqual(v, "GO")
        self.assertEqual(issues, [])
        self.assertEqual(summary["tasks"], 2)

    def test_empty_plan_is_no_go(self):
        v, issues, _ = verdict([])
        self.assertEqual(v, "NO-GO")
        self.assertIn("no_tasks", codes(issues))

    def test_major_open_is_conditional(self):
        v, issues, _ = verdict([row(), ponr_row(),
                                row(id="C-03", criticality="major", status="not_started",
                                    owner="Sofia Marchetti", planned_start="2027-02-13T19:00")])
        self.assertEqual(v, "CONDITIONAL")
        self.assertIn("major_not_ready", codes(issues))

    def test_minor_open_pre_go_live_still_go(self):
        v, _, _ = verdict([row(), ponr_row(),
                           row(id="C-03", criticality="minor", status="not_started",
                               owner="Sofia Marchetti", planned_start="2027-02-13T19:00")])
        self.assertEqual(v, "GO")

    def test_no_ponr_is_conditional(self):
        v, issues, _ = verdict([row(), ponr_row(point_of_no_return="no")])
        self.assertEqual(v, "CONDITIONAL")
        self.assertIn("no_point_of_no_return", codes(issues))

    def test_no_rollback_deadline_is_conditional(self):
        v, issues, _ = cc.validate([row(), ponr_row()])
        self.assertEqual(v, "CONDITIONAL")
        self.assertIn("no_rollback_deadline", codes(issues))


class TestFieldChecks(unittest.TestCase):
    def check(self, rows, code):
        v, issues, _ = verdict(rows)
        self.assertEqual(v, "NO-GO")
        self.assertIn(code, codes(issues))

    def test_duplicate_id(self):
        self.check([row(), row(), ponr_row()], "duplicate_id")

    def test_missing_id(self):
        self.check([row(id=""), ponr_row()], "missing_id")

    def test_missing_owner(self):
        self.check([row(owner=""), ponr_row()], "missing_owner")

    def test_missing_task(self):
        self.check([row(task=""), ponr_row()], "missing_task")

    def test_invalid_phase(self):
        self.check([row(phase="during"), ponr_row()], "invalid_phase")

    def test_invalid_criticality(self):
        self.check([row(criticality="high"), ponr_row()], "invalid_criticality")

    def test_invalid_status(self):
        self.check([row(status="wip"), ponr_row()], "invalid_status")

    def test_invalid_ponr_value(self):
        self.check([row(point_of_no_return="maybe"), ponr_row()],
                   "invalid_point_of_no_return")

    def test_invalid_start(self):
        self.check([row(planned_start="next Friday"), ponr_row()], "invalid_start")

    def test_zero_duration(self):
        self.check([row(duration_min="0"), ponr_row()], "invalid_duration")

    def test_non_numeric_duration(self):
        self.check([row(duration_min="half an hour"), ponr_row()], "invalid_duration")

    def test_multiple_ponr(self):
        self.check([row(point_of_no_return="yes"), ponr_row()],
                   "multiple_points_of_no_return")


class TestDependenciesAndTiming(unittest.TestCase):
    def check(self, rows, code, **kw):
        v, issues, _ = verdict(rows, **kw)
        self.assertEqual(v, "NO-GO")
        self.assertIn(code, codes(issues))

    def test_unknown_dependency(self):
        self.check([row(), ponr_row(depends_on="C-99")], "unknown_dependency")

    def test_self_dependency(self):
        self.check([row(depends_on="C-01"), ponr_row()], "self_dependency")

    def test_dependency_cycle(self):
        a = row(id="C-01", depends_on="C-03")
        b = row(id="C-03", depends_on="C-01", owner="Sofia Marchetti",
                planned_start="2027-02-13T19:00")
        self.check([a, b, ponr_row()], "dependency_cycle")

    def test_dependency_late(self):
        late = ponr_row(planned_start="2027-02-13T18:15")
        self.check([row(), late], "dependency_late",
                   rollback_by=cc.parse_time("2027-02-13T18:15"))

    def test_dependency_exactly_on_time_ok(self):
        on_time = ponr_row(planned_start="2027-02-13T18:30")
        v, issues, _ = verdict([row(), on_time],
                               rollback_by=cc.parse_time("2027-02-13T18:30"))
        self.assertEqual(v, "GO", issues)

    def test_owner_double_booked(self):
        overlap = row(id="C-03", owner="amara osei", planned_start="2027-02-13T18:15",
                      criticality="minor")
        self.check([row(), overlap, ponr_row()], "owner_double_booked")

    def test_owner_back_to_back_ok(self):
        nxt = row(id="C-03", planned_start="2027-02-13T18:30", criticality="minor")
        v, _, _ = verdict([row(), nxt, ponr_row()])
        self.assertEqual(v, "GO")

    def test_skipped_task_does_not_double_book(self):
        skipped = row(id="C-03", planned_start="2027-02-13T18:15",
                      criticality="minor", status="skipped")
        v, _, _ = verdict([row(), skipped, ponr_row()])
        self.assertEqual(v, "GO")

    def test_cutover_before_window(self):
        self.check([row(), ponr_row()], "before_window",
                   window_start=cc.parse_time("2027-02-13T23:00"))

    def test_cutover_after_window(self):
        self.check([row(), ponr_row()], "after_window",
                   window_end=cc.parse_time("2027-02-13T23:00"))

    def test_pre_go_live_outside_window_ok(self):
        v, _, _ = verdict([row(), ponr_row()],
                          window_start=cc.parse_time("2027-02-13T22:00"),
                          window_end=cc.parse_time("2027-02-14T02:00"))
        self.assertEqual(v, "GO")

    def test_rollback_after_ponr(self):
        self.check([row(), ponr_row()], "rollback_too_late",
                   rollback_by=cc.parse_time("2027-02-13T22:11"))

    def test_rollback_exactly_at_ponr_ok(self):
        v, _, _ = verdict([row(), ponr_row()],
                          rollback_by=cc.parse_time("2027-02-13T22:10"))
        self.assertEqual(v, "GO")


class TestReadiness(unittest.TestCase):
    def test_blocking_pre_not_done(self):
        v, issues, _ = verdict([row(status="in_progress"), ponr_row()])
        self.assertEqual(v, "NO-GO")
        self.assertIn("blocking_not_ready", codes(issues))

    def test_blocking_failed_in_cutover(self):
        v, issues, _ = verdict([row(), ponr_row(status="failed")])
        self.assertEqual(v, "NO-GO")
        self.assertIn("blocking_not_ready", codes(issues))

    def test_blocking_skipped(self):
        v, issues, _ = verdict([row(), ponr_row(status="skipped")])
        self.assertEqual(v, "NO-GO")
        self.assertIn("blocking_skipped", codes(issues))

    def test_blocking_done_without_evidence(self):
        v, issues, _ = verdict([row(evidence=""), ponr_row()])
        self.assertEqual(v, "NO-GO")
        self.assertIn("done_without_evidence", codes(issues))

    def test_major_done_without_evidence_is_conditional(self):
        v, issues, _ = verdict([row(criticality="major", evidence=""), ponr_row()])
        self.assertEqual(v, "CONDITIONAL")
        self.assertIn("done_without_evidence", codes(issues))

    def test_major_blocked_is_conditional(self):
        v, _, _ = verdict([row(), ponr_row(),
                           row(id="C-03", criticality="major", status="blocked",
                               owner="Sofia Marchetti", planned_start="2027-02-13T19:00")])
        self.assertEqual(v, "CONDITIONAL")

    def test_cutover_not_started_is_fine(self):
        v, _, _ = verdict([row(), ponr_row(status="not_started")])
        self.assertEqual(v, "GO")


class TestCli(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "cutover_check.py"), *args],
                              capture_output=True, text=True)

    def test_clean_example_go_exit_0(self):
        r = self.run_cli(str(ROOT / "examples/clean-cutover.csv"), *ARGS)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Verdict: GO", r.stdout)

    def test_broken_example_no_go_exit_1(self):
        r = self.run_cli(str(ROOT / "examples/broken-cutover.csv"),
                         "--window-start", "2027-02-13T22:00",
                         "--window-end", "2027-02-14T02:00",
                         "--rollback-decision-by", "2027-02-13T23:00")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Verdict: NO-GO", r.stdout)
        self.assertIn("Blocking problems (4)", r.stdout)
        self.assertIn("Conditions (1)", r.stdout)

    def test_json_output(self):
        r = self.run_cli(str(ROOT / "examples/clean-cutover.csv"), *ARGS, "--json")
        self.assertEqual(r.returncode, 0)
        data = json.loads(r.stdout)
        self.assertEqual(data["verdict"], "GO")
        self.assertEqual(data["summary"]["tasks"], 11)
        self.assertEqual(data["issues"], [])

    def test_help(self):
        r = self.run_cli("--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn("--rollback-decision-by", r.stdout)

    def test_missing_file_exit_2(self):
        r = self.run_cli(str(ROOT / "examples/no-such-file.csv"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("file not found", r.stderr)

    def test_folder_path_exit_2(self):
        r = self.run_cli(str(ROOT / "examples"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("folder", r.stderr)

    def test_empty_file_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "empty.csv"
            p.write_text("")
            r = self.run_cli(str(p))
            self.assertEqual(r.returncode, 2)
            self.assertIn("empty", r.stderr)

    def test_header_only_is_no_go(self):
        r = self.run_cli(str(ROOT / "cutover-checklist.csv"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("Verdict: NO-GO", r.stdout)

    def test_missing_column_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.csv"
            p.write_text("id,task\nC-01,Freeze\n")
            r = self.run_cli(str(p))
            self.assertEqual(r.returncode, 2)
            self.assertIn("missing column", r.stderr)

    def test_bad_datetime_flag_exit_2(self):
        r = self.run_cli(str(ROOT / "examples/clean-cutover.csv"),
                         "--window-start", "tomorrow")
        self.assertEqual(r.returncode, 2)

    def test_window_end_before_start_exit_2(self):
        r = self.run_cli(str(ROOT / "examples/clean-cutover.csv"),
                         "--window-start", "2027-02-14T02:00",
                         "--window-end", "2027-02-13T22:00")
        self.assertEqual(r.returncode, 2)

    def test_report_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "decision-report.md"
            r = self.run_cli(str(ROOT / "examples/clean-cutover.csv"), *ARGS,
                             "--report", str(report))
            self.assertEqual(r.returncode, 0)
            text = report.read_text()
            self.assertIn("Verdict: **GO**", text)
            self.assertIn("Blocking problems (0)", text)

    def test_fail_on_conditional(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.csv"
            lines = [HEADER,
                     "C-01,pre_go_live,Freeze,Amara Osei,2027-02-13T18:00,30,,blocking,done,Tag,no",
                     "C-02,cutover,Migrate,Daniel Reyes,2027-02-13T22:10,60,C-01,blocking,not_started,,yes",
                     "C-03,pre_go_live,Rota,Sofia Marchetti,2027-02-13T19:00,20,,major,not_started,,no"]
            p.write_text("\n".join(lines) + "\n")
            ok = self.run_cli(str(p), "--rollback-decision-by", "2027-02-13T22:10")
            self.assertEqual(ok.returncode, 0)
            self.assertIn("CONDITIONAL", ok.stdout)
            strict = self.run_cli(str(p), "--rollback-decision-by", "2027-02-13T22:10",
                                  "--fail-on-conditional")
            self.assertEqual(strict.returncode, 1)

    def test_wrapper_runs_via_python(self):
        # Invoke through sys.executable so the test passes in a raw clone
        # even when the wrapper's executable bit was lost in upload.
        r = subprocess.run([sys.executable, str(ROOT / "cutover-check"),
                            str(ROOT / "examples/clean-cutover.csv"), *ARGS],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Verdict: GO", r.stdout)

    def test_timezone_aware_times_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.csv"
            lines = [HEADER,
                     "C-01,pre_go_live,Freeze,Amara Osei,2027-02-13T18:00Z,30,,blocking,done,Tag,no",
                     "C-02,cutover,Migrate,Daniel Reyes,2027-02-13T22:10Z,60,C-01,blocking,not_started,,yes"]
            p.write_text("\n".join(lines) + "\n")
            r = self.run_cli(str(p), "--rollback-decision-by", "2027-02-13T22:10Z")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("Verdict: GO", r.stdout)


if __name__ == "__main__":
    unittest.main()
