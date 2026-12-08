#!/bin/sh
# Demo: clean plan -> GO (exit 0), broken plan -> NO-GO (exit 1).
set -u
cd "$(dirname "$0")/.." || exit 2
echo "== Clean plan (expect GO) =="
python3 cutover_check.py examples/clean-cutover.csv \
  --window-start 2027-02-13T22:00 --window-end 2027-02-14T02:00 \
  --rollback-decision-by 2027-02-13T22:10
echo "exit code: $?"
echo
echo "== Broken plan (expect NO-GO) =="
python3 cutover_check.py examples/broken-cutover.csv \
  --window-start 2027-02-13T22:00 --window-end 2027-02-14T02:00 \
  --rollback-decision-by 2027-02-13T23:00
echo "exit code: $?"
