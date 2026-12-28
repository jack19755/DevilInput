#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare the shared C++ decoder in Linux and a trusted local Windows build.

No desktop, registration, network or input history. The only input is the
synthetic typing_cases() fixture used by the existing latency benchmark.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'lab'))
from perf18 import typing_cases

DIST=ROOT/'build/win22/dist'
ARCHIVE='DevilInput-2.2.0-x64-Portable.zip'


def ubuntu_models():
    # Pin both test engines to the unmodified Ubuntu release, independently
    # of the ZIP digest. Neither a stale local model nor a fresh training run
    # can silently replace an official resource in this comparison.
    models={}
    for row in (ROOT/'windows/models.sha256').read_text('ascii').splitlines():
        match=re.fullmatch(r'([0-9a-f]{64})  ([a-zA-Z0-9_-]+[.](?:nn|bin|json|sqlite|txt))',row)
        if not match or match[2] in models:
            raise ValueError('Bad entry in windows/models.sha256')
        digest,name=match.groups()
        if sha256((ROOT/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('Ubuntu workspace resource differs from release: '+name)
        models[name]=digest
    if len(models)!=22:raise ValueError('Incomplete Ubuntu model manifest')
    return models


def samples():
    for _,code,left,earlier,_ in typing_cases():
        prefix='。'.join((*earlier,left))
        for i in range(1,len(code)+1):
            yield (prefix+':' if prefix else '')+code[:i]


def unpack(dist, folder, self_test, models, linux):
    # A checksum verifies build consistency only. Use your own build.
    archive=dist/ARCHIVE
    digest=sha256(archive.read_bytes()).hexdigest()
    if f'{digest}  {ARCHIVE}' not in (dist/'SHA256SUMS').read_text().splitlines():
        raise ValueError('ZIP and SHA256SUMS disagree')
    cli='DevilInput-Check.exe'
    folder.mkdir()
    linux.mkdir()
    for name in models:
        (linux/name).symlink_to(ROOT/name)
    # Rebuild the native statistics index from the Ubuntu source resources
    # in isolation, rather than borrowing the binary from the Windows ZIP.
    subprocess.run([sys.executable,'-IB','core/statbuild.py','--models',linux,
                    '--output',linux/'desktop.bin'],cwd=ROOT,check=True,stdout=subprocess.DEVNULL)
    with ZipFile(archive) as z:
        extra=('DevilInput.dll','DevilInput-ComTest.exe') if self_test else ()
        if len(z.namelist())!=len(set(z.namelist())):raise ValueError('Duplicate ZIP entry')
        for name in (*models,'desktop.bin',cli,*extra):
            data=z.read(archive.stem+'/'+name)
            if (name in models or name=='desktop.bin') and data!=(linux/name).read_bytes():
                raise ValueError('Different resource in the two builds: '+name)
            (folder/name).write_bytes(data)
    return folder/cli,digest


def native_probe(work):
    subprocess.run([sys.executable,'-IB','core/topicbuild.py',work/'topic.inc'],cwd=ROOT,check=True)
    subprocess.run([sys.executable,'-IB','core/phrasebuild.py',work/'phrase.inc'],cwd=ROOT,check=True)
    binary=work/'core_probe'
    subprocess.run(['g++','-pthread','-std=c++17','-O3','-Wall','-Wextra',
                    '-fno-math-errno','-fno-signed-zeros','-fno-trapping-math',
                    '-fassociative-math','-I',work,'lab/core_probe.cc','core/decoder.cpp',
                    'neural/decode.cc','neural/spelling.cc','neural/noisy.cc','neural/context.cc','neural/ngram.cc',
                    '-o',binary],cwd=ROOT,check=True)
    return binary


def ibus_results():
    # Test the actual C ABI and Python presentation layer as well as the
    # native probe. The synthetic samples need no display or desktop bus.
    sys.path.insert(0,str(ROOT))
    from lexicon import Dictionary, Decoder
    model=Dictionary(backend='core')
    decoder=Decoder(model)
    try:
        for _,code,left,earlier,_ in typing_cases():
            decoder.clear()
            for i in range(1,len(code)+1):
                decoder.refresh(code[:i],left,earlier=earlier)
                decoder.ensure(5)
                yield [f'{word}/{used}' for word,used in
                       (decoder.select(j) for j in range(min(5,len(decoder.items))))]
    finally:
        decoder.close()
        model.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dist',type=Path,default=DIST,help='directory containing a trusted local ZIP and SHA256SUMS')
    parser.add_argument('--wine',default=shutil.which('wine64') or '/usr/lib/wine/wine64')
    parser.add_argument('--self-test',action='store_true',
                        help='also check keyboard, direct COM, missing and damaged models')
    parser.add_argument('--json',type=Path)
    args=parser.parse_args()
    cases=list(samples())
    models=ubuntu_models()
    with TemporaryDirectory(prefix='devilinput-parity-') as temp:
        work=Path(temp)
        resources=work/'linux'
        cli,digest=unpack(args.dist,work/'中文 试打',args.self_test,models,resources)
        index_digest=sha256((resources/'desktop.bin').read_bytes()).hexdigest()
        native=native_probe(work)
        env=dict(os.environ)
        for var in ('DISPLAY','WAYLAND_DISPLAY','DBUS_SESSION_BUS_ADDRESS','IBUS_ADDRESS','IBUS_ADDRESS_FILE'):
            env.pop(var,None)
        env.update(WINEDEBUG='-all',WINEPREFIX=str(work/'wine'),WINEDLLOVERRIDES='mscoree,mshtml=',
                   XDG_RUNTIME_DIR=temp,HOME=temp,LANG='C.UTF-8',LC_ALL='C.UTF-8')
        def run(argv,cwd=ROOT):
            output=subprocess.check_output(argv,cwd=cwd,env=env,timeout=120)
            rows=[line.split() for line in output.decode('utf-8').splitlines()]
            if len(rows)!=len(cases) or [line[0] for line in rows]!=cases:
                raise RuntimeError('Unexpected probe output')
            return [line[1:] for line in rows]
        linux=run([native,*cases],resources)
        try:
            windows=run([args.wine,cli,*cases])
            if args.self_test:
                def smoke(*argv):
                    subprocess.run([args.wine,*argv],cwd=ROOT,env=env,check=True,timeout=90)
                smoke(cli,'--require-discourse')
                smoke(cli.with_name('DevilInput-ComTest.exe'))
                # Only the private extraction is modified. No registration, no GUI.
                weight=cli.with_name('discourse.nn')
                weight.rename(work/'saved.nn')
                smoke(cli,'--require-fallback')
                weight.write_bytes(b'HSDISC01')
                smoke(cli,'--require-fallback')
        finally:
            # The private Wine server can flush registry data after the last
            # console process exits. Wait for it before removing this prefix.
            if (work/'wine').is_dir():
                server=Path(args.wine).with_name('wineserver64')
                if not server.is_file():
                    server=shutil.which('wineserver') or 'wineserver'
                subprocess.run([server,'-w'],cwd=ROOT,env=env,timeout=60,check=True)
    adapter=list(ibus_results())
    mismatches=[i for i,(a,b) in enumerate(zip(adapter,windows)) if a!=b]
    if len(adapter)!=len(cases):raise RuntimeError('Incomplete IBus replay')
    first=sum(a[:1]!=b[:1] for a,b in zip(linux,windows))
    different=[i for i,(a,b) in enumerate(zip(linux,windows)) if a!=b]
    summary=dict(self_test=args.self_test,cases=len(cases),ibus_mismatches=len(mismatches),changed_first=first,changed_top5_including_offsets=len(different),
                 first_changed_steps=[i+1 for i in different[:20]],archive_sha256=digest,
                 verified_ubuntu_resources=len(models),desktop_index_sha256=index_digest,
                 fixture_sha256=sha256('\n'.join(cases).encode()).hexdigest())
    print(json.dumps(summary,ensure_ascii=False))
    if args.json:
        args.json.write_text(json.dumps(summary,indent=2,ensure_ascii=False)+'\n')
    if different or mismatches:raise SystemExit(1)


if __name__=='__main__':
    main()
