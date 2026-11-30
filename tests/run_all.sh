#!/usr/bin/env bash
# All tests: unit (no deps), daemon (needs tmux), UI uz + en (needs node 22+ and Chrome; skipped if missing).
set -uo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
fail=0
run() { echo "== $*"; "$@" || fail=1; }
run "$PY" -W ignore tests/unit_test.py
if command -v tmux >/dev/null; then
  out="$("$PY" tests/daemon_test.py 2>&1)"; echo "$out" | grep -v '^PASS'
  echo "$out" | grep -q '^FAIL' && fail=1
  echo "$out" | tail -1 | grep -Eq '^([0-9]+)/\1 ' || fail=1
else
  echo "== daemon_test skipped (no tmux)"
fi
CHROME="${CHROME:-$(command -v google-chrome || command -v chromium || command -v chromium-browser || true)}"
if command -v node >/dev/null && [ -n "$CHROME" ]; then
  export CHROME
  for lang in uz en; do
    CB_TEST_LANG=$lang "$PY" tests/serve.py >/dev/null 2>&1 & srv=$!
    tmux new-session -d -s cbt-ui cat 2>/dev/null
    sleep 1.5
    if [ $lang = uz ]; then out="$(node tests/ui_test.mjs "$PWD/tests" 2>&1)"; else out="$(node tests/ui_en_test.mjs "$PWD/tests" 2>&1)"; fi
    echo "== ui ($lang)"; echo "$out" | grep -v '^PASS'
    echo "$out" | grep -q '^FAIL' && fail=1
    kill $srv 2>/dev/null; wait $srv 2>/dev/null
    tmux kill-session -t =cbt-ui 2>/dev/null
  done
else
  echo "== UI tests skipped (need node + Chrome)"
fi
[ $fail = 0 ] && echo "ALL PASSED" || echo "SOME TESTS FAILED"
exit $fail
