"""Prepare the installer payload and keep the ZIP limited to the same audited files plus tests."""
from pathlib import Path
from hashlib import sha256
import json
import os
import shutil
import sys
import zipfile

root=Path(__file__).resolve().parents[1]
dist=Path(sys.argv[3]).resolve()
out=dist.parent
payload=out/'payload'
models=Path(sys.argv[1])
weights=['forward.nn','reverse.nn','context.nn','noisy_fwd.nn','noisy_rev.nn','spelling.bin']
files=['DevilInput.dll','DevilInput-Preview.exe','dictionary.bin',*weights,
       'discourse.nn','README.txt','COPYING','NOTICE.md']
for name in weights:
    shutil.copyfile(models/name,payload/name)
# v1.6.0 model bundles predate this network. A local training run writes
# discourse.nn to the repository root, or DISCOURSE_MODEL overrides it.
source=models/'discourse.nn'
discourse=Path(os.environ.get('DISCOURSE_MODEL',source if source.is_file() else root/'discourse.nn'))
if not discourse.is_file():
    raise SystemExit('Missing discourse.nn. Set DISCOURSE_MODEL to a trained HSDISC01 network.')
data=discourse.read_bytes()
if not data.startswith(b'HSDISC01'):
    raise SystemExit('Unexpected discourse.nn format')
expected=json.loads((root/'discourse.json').read_bytes())['parameters']
if (sha256(data).hexdigest()!=expected['discourse.nn'] or
        sha256((root/'syllables.json').read_bytes()).hexdigest()!=expected['syllables.json']):
    raise SystemExit('Mismatched discourse weights or pronunciation vocabulary')
(payload/'discourse.nn').write_bytes(data)
with (payload/'dictionary.bin').open('rb') as f:
    expected_header=b'DEVILPY1'+sha256((root/'syllables.json').read_bytes()).digest()
    if f.read(len(expected_header))!=expected_header:
        raise SystemExit('Mismatched dictionary format or pronunciation vocabulary')
shutil.copyfile(root/'COPYING',payload/'COPYING')
(payload/'README.txt').write_text((root/'windows/README.md').read_text()+'\n\n'+
                                 (root/'windows/registration.md').read_text(),encoding='utf-8-sig')
notices=[(root/'NOTICE.md').read_text(),
         '## Windows 版说明\n\n2.0 开发版使用 core/lexbuild.py 将上列雾凇拼音字表、基础词表和本项目的静态词频、短语与读音合并、去重、加权并编为 dictionary.bin。原字表和基础词表的版本与来源同上。下附语料许可及署名文件。']
for glob in ['*/LICENSE*.txt','*/COPYRIGHT*.txt','*/SOURCES.md']:
    for f in sorted((root/'corpus').glob(glob)):
        notices.extend(['## '+str(f.relative_to(root)),f.read_text()])
(payload/'NOTICE.md').write_text('\n\n'.join(notices))
with (out/'payload.rs').open('w') as f:
    print('const FILES: &[(&str, &[u8])] = &[',file=f)
    for name in files:
        print(f'    ("{name}", include_bytes!(r#"{payload/name}"#)),',file=f)
    print('];',file=f)
folder=sys.argv[2]+'-Portable'
with zipfile.ZipFile(dist/(folder+'.zip'),'w',zipfile.ZIP_DEFLATED,compresslevel=7) as z:
    for name in files+['DevilInput-Check.exe','DevilInput-ComTest.exe','DevilInput-TsfTest.exe']:
        z.write(payload/name,folder+'/'+name)
