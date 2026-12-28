#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -eu
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
exec /usr/bin/python3 -IB "$root/preview.py" "$@"
