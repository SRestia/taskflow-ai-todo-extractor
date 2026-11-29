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

run_check 'Python dependency consistency' python -m pip check
run_check 'Django system checks' python manage.py check
run_check 'Missing migrations' python manage.py makemigrations --check --dry-run
run_check 'Apply migrations to isolated CI database' python manage.py migrate --noinput
run_check 'Applied migrations' python manage.py migrate --check
run_check 'Full PostgreSQL test suite' python -m pytest --junitxml=/results/backend-junit.xml
exit "$status"
