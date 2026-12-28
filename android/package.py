#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Package only the verified 2.2.0 asset list, never a directory of local files."""
import hashlib
from pathlib import Path
import re
import sys
from zipfile import ZipFile, ZIP_STORED, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build/android'
DESKTOP = '81a16fb40077acbd3da73ef131c12194952b725e6ecf292bb55169ad9f78cd7d'


def models():
    entries = (ROOT / 'windows/models.sha256').read_text('ascii')
    entries += DESKTOP + '  desktop.bin\n'
    pairs = {}
    for line in entries.splitlines():
        digest, name = line.split('  ')
        if not re.fullmatch('[a-z_]+[.][a-z]+', name) or name in pairs:
            raise ValueError('Invalid model manifest')
        pairs[name] = digest
    if len(pairs) != 23:
        raise ValueError('22 original assets and desktop.bin required')
    return pairs, entries


def check(data, name, expected):
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f'Inconsistent with 2.2.0 release: {name}')


def notices():
    yield 'COPYING', (ROOT / 'COPYING').read_bytes()
    yield 'NOTICE.md', (ROOT / 'NOTICE.md').read_bytes()
    for pattern in ['*/LICENSE*.txt', '*/COPYRIGHT*.txt', '*/SOURCES.md']:
        for f in sorted((ROOT / 'corpus').glob(pattern)):
            yield f.relative_to(ROOT).as_posix(), f.read_bytes()


def package(apk, abis):
    pairs, manifest = models()
    with ZipFile(apk, 'a', compression=ZIP_DEFLATED, compresslevel=5) as z:
        z.write(OUT / 'dex/classes.dex', 'classes.dex')
        for abi in abis:
            z.write(OUT / abi / 'libdevil.so', f'lib/{abi}/libdevil.so', ZIP_STORED)
        for name, expected in pairs.items():
            data = (ROOT / name).read_bytes()
            check(data, name, expected)
            z.writestr('assets/models/' + name, data)
        z.writestr('assets/models.sha256', manifest)
        for name, data in notices():
            z.writestr('assets/licenses/' + name, data)


def verify(apk):
    pairs, manifest = models()
    with ZipFile(apk) as z:
        if len(z.namelist()) != len(set(z.namelist())):
            raise ValueError('Duplicate contents')
        if z.read('assets/models.sha256') != manifest.encode('ascii'):
            raise ValueError('Unexpected manifest')
        for name, expected in pairs.items():
            check(z.read('assets/models/' + name), name, expected)
        for name, data in notices():
            if data != z.read('assets/licenses/' + name):
                raise ValueError('Missing notices')
        for abi, machine in [('arm64-v8a', 183), ('x86_64', 62)]:
            entry = z.getinfo(f'lib/{abi}/libdevil.so')
            data = z.read(entry)
            if (entry.compress_type != ZIP_STORED or data[:4] != b'\x7fELF'
                    or int.from_bytes(data[18:20], 'little') != machine
                    or b'Java_org_devilinput_ime_NativeDecoder_lookup' not in data):
                raise ValueError(f'Invalid native library for {abi}')
    print('Verified 23 shared assets, Android JNI libraries and notices')


if __name__ == '__main__':
    if sys.argv[1] == 'verify':
        verify(sys.argv[2])
    elif sys.argv[1] == 'add':
        package(sys.argv[2], sys.argv[3:])
    else:
        raise SystemExit('expected add or verify')
