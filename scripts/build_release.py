#!/usr/bin/python3
"""Make deterministic release archives from reviewed tracked files and local model assets."""
import argparse
import gzip
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import shutil
import stat
import zipfile
import subprocess
import sys
import tarfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import manage

VERSION = ET.parse(ROOT / 'ibus/hunshimowang.xml.in').findtext('version')
PRODUCT = 'DevilInput-' + VERSION
OUT = ROOT / 'build' / 'release' / PRODUCT
MODELS = {p for p in manage.FILES if p.endswith(('.bin', '.nn', '.sqlite', '.json', '.txt'))}
NATIVE = 'hunshi_neural.so'


def archive(name, top, paths):
    sums = []
    with (OUT / name).open('wb') as f, gzip.GzipFile(filename='',fileobj=f,mode='wb',mtime=0,compresslevel=6) as gz, \
            tarfile.open(fileobj=gz,mode='w',format=tarfile.GNU_FORMAT) as tar:
        def add(filename,data,mode):
            info = tarfile.TarInfo(f'{top}/{filename}')
            info.mode = mode
            info.size = len(data)
            tar.addfile(info,BytesIO(data))
        for key in sorted(paths):
            path = ROOT / key
            if (path.is_symlink() or not path.is_file() or '\n' in key or '\\' in key
                    or key.startswith(('/', '.', 'build/')) or '..' in Path(key).parts):
                raise ValueError(key)
            data = path.read_bytes()
            sums.append(f'{sha256(data).hexdigest()}  {key}\n')
            add(key,data,0o755 if path.stat().st_mode & stat.S_IXUSR else 0o644)
        add('SHA256SUMS',''.join(sums).encode(),0o644)
    return sha256((OUT/name).read_bytes()).hexdigest()


def include_windows(folder, checks):
    """Only publish the exact tested Windows pair and its shared resources."""
    stem = PRODUCT + '-x64'
    manifest = (folder/'SHA256SUMS').read_text('ascii').splitlines()
    for name in (stem+'-Setup.exe', stem+'-Portable.zip'):
        src = folder/name
        digest = sha256(src.read_bytes()).hexdigest()
        if src.is_symlink() or f'{digest}  {name}' not in manifest:
            raise ValueError(f'Windows manifest mismatch: {name}')
        if name.endswith('.zip'):
            with zipfile.ZipFile(src) as archive:
                members = archive.namelist()
                if len(members) != len(set(members)) or archive.testzip():
                    raise ValueError('Invalid Windows portable archive')
                for asset in sorted(MODELS):
                    if archive.read(src.stem+'/'+asset) != (ROOT/asset).read_bytes():
                        raise ValueError(f'Windows and Ubuntu differ: {asset}')
        if src.resolve() != (OUT/name).resolve():
            shutil.copyfile(src, OUT/name)
        checks[name] = digest


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--pin', action='store_true',help='Update the bootstrap hash before committing')
    parser.add_argument('--windows-dir', type=Path, help='Add verified x64 binaries to the release manifest')
    args=parser.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    subprocess.run(['/usr/bin/python3','-IB','scripts/verify_models.py'],cwd=ROOT,check=True)
    files = set(subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode().split('\0'))-{''}
    tracked = {x for x in files if x.startswith(('core/','corpus/','docs/','neural/','lab/','ibus/','tests/'))
               or x in set(manage.FILES) | set(manage.RETIRED) | {'try.sh','preview.py','NOTICE.md','language.json','manage.py','setup.sh','scripts/verify_models.py'}}
    if not {'core/decoder.cpp','core/phrasebuild.py','core/phrase_rank.hpp','core/repair_rank.hpp',
            'core/neural_rank.hpp','core/statbuild.py','core/parallel.hpp','tests/reference.py',
            'try.sh','preview.py','NOTICE.md','setup.sh','scripts/verify_models.py','manage.py','ibus/hunshimowang.xml.in'} <= tracked:
        raise RuntimeError('Stage the release sources in Git before packaging')
    if (ROOT/NATIVE).read_bytes()[:6]!=b'\x7fELF\x02\x01' or (ROOT/NATIVE).read_bytes()[18:20]!=b'\x3e\x00':
        raise RuntimeError('The prebuilt library must be Linux amd64')
    bundled=tracked | MODELS | {NATIVE}
    if set(manage.FILES)-bundled:
        raise RuntimeError('Incomplete runtime package')
    notices={p for p in tracked if p in {'NOTICE.md','COPYING','MODEL.md','language.json'}
             or (p.startswith('corpus/') and p.endswith(('.md','.txt','.json'))
                 and (p.endswith(('SOURCES.md','.json')) or Path(p).name.startswith(('LICENSE','COPYRIGHT'))))}
    runtime=PRODUCT+'-ubuntu.tar.gz'
    weights=PRODUCT+'-models.tar.gz'
    portable=PRODUCT+'-ubuntu-portable.tar.gz'
    trial=MODELS | notices | {NATIVE,'try.sh','preview.py','lexicon.py','desktop_core.py',
                               'README.md','mo.svg'}
    checks = {runtime: archive(runtime, PRODUCT, bundled),
              portable: archive(portable, PRODUCT+'-ubuntu-portable', trial),
              weights: archive(weights, PRODUCT+'-models', MODELS | notices)}
    if args.windows_dir:
        include_windows(args.windows_dir,checks)
    installer=ROOT/'install.sh'
    data=installer.read_text()
    if args.pin:
        data=re.sub(r"^version='[0-9]+\.[0-9]+\.[0-9]+'$",f"version='{VERSION}'",data,flags=re.M)
        data=re.sub(r"^sha256='(?:PENDING|[a-f0-9]{64})'$",f"sha256='{checks[runtime]}'",data,flags=re.M)
        data=re.sub(r"^preview_sha256='(?:PENDING|[a-f0-9]{64})'$",f"preview_sha256='{checks[portable]}'",data,flags=re.M)
    if f"version='{VERSION}'" not in data:
        raise RuntimeError('Bootstrap and IBus XML versions must agree')
    if (f"sha256='{checks[runtime]}'" not in data or
            f"preview_sha256='{checks[portable]}'" not in data):
        raise RuntimeError('Package changed. Review inputs and rerun with --pin.')
    if args.pin:
        installer.write_text(data)
    (OUT/'install.sh').write_bytes(installer.read_bytes())
    (OUT/'install.sh').chmod(0o755)
    checks['install.sh']=sha256(installer.read_bytes()).hexdigest()
    manifest=''.join(f'{digest}  {filename}\n' for filename,digest in checks.items())
    (OUT/'SHA256SUMS').write_text(manifest)
    print(manifest,end='')


if __name__=='__main__':
    main()
