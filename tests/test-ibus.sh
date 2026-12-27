#!/bin/sh
# The caller's desktop address, input context and user dictionaries never enter the test.
set -eu
exec /usr/bin/python3 -IB "$(dirname "$0")/check_ibus.py"
