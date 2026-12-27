#!/bin/sh
# Runs every test module at the same time; fails if any of them fails.
cd "$(dirname "$0")/.." || exit 1
pids=""
for f in tests/test_*.py; do
    /usr/bin/python3 -m unittest "tests.$(basename "$f" .py)" & pids="$pids $!"
done
code=0
for p in $pids; do wait "$p" || code=1; done
[ $code = 0 ] && echo "ALL PASSED" || echo "FAILED"
exit $code
