#!/bin/sh
set -u

status=0
run_check() {
    printf '\n=== %s ===\n' "$1"
    shift
    if "$@"; then
        printf 'PASS\n'
    else
        status=1
        printf 'FAIL\n'
    fi
}

run_check 'Frontend lint' npm run lint
run_check 'Frontend typecheck' npm run typecheck
run_check 'Frontend test suite' npm test -- --reporter=default --reporter=junit --outputFile=/results/frontend-junit.xml
run_check 'Frontend production build' npm run build
exit "$status"
