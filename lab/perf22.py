#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline comparison with an installed 2.1.0 snapshot.

Reuse the 2.1 samples, timing boundaries, correctness and edit checks verbatim.
In the new worker, additionally require the native model set and reject any
imports of the former Python ranking, prediction or typo-correction modules.
Only module names, aggregate metrics and synthetic case indices are reported.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import perf21

BUILD = perf21.old.BUILD / 'perf22'
RANKING_MODULES = frozenset({
    'context_lm', 'discourse_lm', 'neural_lm', 'ranker', 'robust', 'short_rank', 'spelling',
})


class ImportWatch:
    """Observe module resolution without changing the selected loader."""
    def __init__(self):
        self.names = set()

    def find_spec(self, fullname, path, target=None):
        name = fullname.rsplit('.', 1)[-1]
        if name in RANKING_MODULES:
            self.names.add(name)
        return None


watch = ImportWatch()
if __name__ == '__mp_main__':
    # The spawn child executes this before perf18.worker imports lexicon.
    # Also catch imports removed from sys.modules before the next snapshot.
    sys.meta_path.insert(0, watch)


class NativeProbe(perf21.Probe):
    def usage(self):
        data = super().usage()
        loaded = {name.rsplit('.', 1)[-1] for name in sys.modules}
        data.update(native_features=self.features,
                    python_rankers=sorted(watch.names | (loaded & RANKING_MODULES)))
        return data


def check_native(report):
    snapshots = tuple(report['snapshots'].values())
    for engine in perf21.old.ENGINES:
        report[engine + '_python_rankers'] = sorted({
            name for snap in snapshots for name in snap[engine]['python_rankers']
        })
    report['no_python_rankers_verified'] = not report['new_python_rankers']
    report['native_features_verified'] = all(
        isinstance(row['new']['native_features'], int) and
        row['new']['native_features'] & 31 == 31 for row in snapshots
    )
    for key in ('base_python_rankers', 'new_python_rankers',
                'no_python_rankers_verified', 'native_features_verified'):
        print(key, report[key])
    return report['no_python_rankers_verified'] and report['native_features_verified']


if __name__ == '__main__':
    perf21.main(build=BUILD, description=__doc__, probe_type=NativeProbe, audit=check_native)
