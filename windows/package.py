"""Prepare the installer payload and keep the ZIP limited to the same audited files plus tests."""
from pathlib import Path
import shutil
import sys
import zipfile

root=Path(__file__).resolve().parents[1]
out=root/'build/windows'
payload=out/'payload'
files=['DevilInput.dll','DevilInput-Preview.exe','dictionary.bin','forward.nn','reverse.nn',
       'context.nn','noisy_fwd.nn','noisy_rev.nn','spelling.bin','README.txt','COPYING','NOTICE.md']
for name in files[3:9]:
    shutil.copyfile(Path(sys.argv[1])/name,payload/name)
shutil.copyfile(root/'COPYING',payload/'COPYING')
(payload/'README.txt').write_text((root/'windows/README.md').read_text()+'\n\n'+
                                 (root/'windows/registration.md').read_text(),encoding='utf-8-sig')
notices=[(root/'NOTICE.md').read_text(),
         '## Windows 版说明\n\n2026-12-27 使用 windows/lexbuild.py 将上列雾凇拼音字表、基础词表和本项目的静态词频、短语与读音合并、去重、加权并编为 dictionary.bin。原字表和基础词表的版本与来源同上。下附语料许可及署名文件。']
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
with zipfile.ZipFile(out/'dist'/(folder+'.zip'),'w',zipfile.ZIP_DEFLATED,compresslevel=7) as z:
    for name in files+['DevilInput-Check.exe','DevilInput-ComTest.exe','DevilInput-TsfTest.exe']:
        z.write(payload/name,folder+'/'+name)
