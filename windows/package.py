#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare the same checked resources for the x64 installer and portable ZIP."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ROOT / 'windows/models.sha256'
EXTRAS = ['DevilInput-Check.exe', 'DevilInput-ComTest.exe', 'DevilInput-TsfTest.exe']


def manifest():
    # Runtime resources from the published DevilInput-2.1.0-models.tar.gz.
    # Never include arbitrary entries from the local training or output tree.
    checks = {}
    for line in CHECKS.read_text('ascii').splitlines():
        match = re.fullmatch(r'([0-9a-f]{64})  ([a-z_]+\.[a-z]+)', line)
        if not match or match[2] in checks:
            raise ValueError(f'Invalid entry in {CHECKS.name}')
        checks[match[2]] = match[1]
    if len(checks) != 22:
        raise ValueError('Expected all 22 Ubuntu 2.1.0 runtime assets')
    return checks


def validate(source, expected):
    data = source.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError(f'{source.name} does not match Ubuntu 2.1.0')
    return data


def stage(payload, models, checks):
    # The topic compiler reads these metadata files from the source tree.
    for name in ('syllables.json', 'noisy.json', 'discourse.json'):
        validate(ROOT / name, checks[name])
    overrides = {'dictionary.bin': 'CORE_DICTIONARY', 'discourse.nn': 'DISCOURSE_MODEL'}
    for name, digest in checks.items():
        source = Path(os.getenv(overrides[name]) or models / name) if name in overrides else models / name
        data = validate(source, digest)
        (payload / name).write_bytes(data)


def verify_index(payload, checks):
    index = (payload / 'desktop.bin').read_bytes()
    if (index[:8] != b'DEVSTA21' or len(index) <= 136
            or index[8:40] != sha256(index[40:]).digest()
            or index[40:72].hex() != checks['language.sqlite']
            or index[72:104] != (payload / 'ngram.bin').read_bytes()[40:72]
            or index[104:136] != (payload / 'phrase_prior.bin').read_bytes()[8:40]):
        raise ValueError('Mismatched desktop.bin index')


def documentation(payload):
    shutil.copyfile(ROOT / 'COPYING', payload / 'COPYING')
    readme = '\n\n'.join((ROOT / 'windows' / f).read_text() for f in ('README.md', 'registration.md'))
    (payload / 'README.txt').write_text(readme, encoding='utf-8-sig')
    notices = [(ROOT / 'NOTICE.md').read_text(),
               '## Windows 版说明\n\n2.1.0 沿用 Ubuntu 2.1.0 的 22 个词库、模型及配套文件。'
               '构建时通过 core/statbuild.py 从同一批资源生成 Windows 辅助索引 desktop.bin。'
               '原始资源的版本和来源见上文。下附语料许可及署名文件。']
    for glob in ['*/LICENSE*.txt', '*/COPYRIGHT*.txt', '*/SOURCES.md']:
        for f in sorted((ROOT / 'corpus').glob(glob)):
            notices.extend(['## ' + str(f.relative_to(ROOT)), f.read_text()])
    (payload / 'NOTICE.md').write_text('\n\n'.join(notices))


def package(dist, stem, payload, checks):
    for name, digest in checks.items():
        validate(payload / name, digest)
    verify_index(payload, checks)
    documentation(payload)
    files = ['DevilInput.dll', 'DevilInput-Preview.exe', *checks, 'desktop.bin',
             'README.txt', 'COPYING', 'NOTICE.md']
    # Relative paths are resolved from the generated Rust source file.
    with (dist.parent / 'payload.rs').open('w') as f:
        print('const FILES: &[(&str, &[u8])] = &[', file=f)
        for name in files:
            print(f'    ("{name}", include_bytes!("payload/{name}")),', file=f)
        print('];', file=f)
    folder = stem + '-Portable'
    with zipfile.ZipFile(dist / (folder + '.zip'), 'w') as z:
        for name in files + EXTRAS:
            # Pin ZIP metadata so rebuilding does not record local mtimes.
            info = zipfile.ZipInfo(folder + '/' + name)
            info.create_system = 3
            info.external_attr = (0o100755 if name.endswith('.exe') else 0o100644) << 16
            z.writestr(info, (payload / name).read_bytes(),
                       compress_type=zipfile.ZIP_DEFLATED, compresslevel=7)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('models', type=Path)
    parser.add_argument('stem')
    parser.add_argument('dist', type=Path)
    parser.add_argument('--stage', action='store_true')
    args = parser.parse_args()
    payload = args.dist.resolve().parent / 'payload'
    checks = manifest()
    if args.stage:
        stage(payload, args.models, checks)
    else:
        package(args.dist, args.stem, payload, checks)


if __name__ == '__main__':
    main()
