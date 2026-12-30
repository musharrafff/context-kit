#!/bin/sh
finish() {
    if [ -t 0 ]; then
        printf '\nPress Return to close.'
        read -r answer
    fi
    exit "$1"
}

case "$0" in
    */*) folder=${0%/*} ;;
    *) folder=. ;;
esac
CDPATH='' cd -P "${folder:-/}" && [ -f hub.py ] || {
    echo "Cannot find hub.py. Extract the entire Context Kit folder and try again."
    finish 1
}
if ! python3 -I -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
    echo "Context Kit needs Python 3.10 or newer."
    echo "Install it from https://www.python.org/downloads/ and run this again."
    finish 1
fi

if [ -f private/settings.json ]; then
    python3 hub.py up
else
    python3 hub.py demo
fi
result=$?
if [ "$result" -ne 0 ]; then
    echo "Context Kit stopped with exit code $result. Check the message above."
fi
finish "$result"
