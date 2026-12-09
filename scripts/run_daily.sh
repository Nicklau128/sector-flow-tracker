#!/usr/bin/env bash
# Daily job: collect the day's raw CSV from Futu OpenD, then append its report rows.
# Schedule after the US close (e.g. 22:00 London).
# collector exit 1 = some tickers had errors (CSV still written) -> still build the report.
set -u
cd "$(dirname "$0")/.."
python -m sectorscan "$@"; rc=$?
if [ $rc -le 1 ]; then python -m sectorscan.report || rc=2; fi
exit $rc
