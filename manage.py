#!/usr/bin/python3
"""Install an independent IBus engine into this user's GNOME session."""
import argparse
from contextlib import suppress
from hashlib import sha256
import os
import shlex
from pathlib import Path
from stat import S_ISREG
import subprocess
import sys
import tempfile
import time
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from gi.repository import Gio, GLib

ROOT = Path(__file__).resolve().parent
APP = Path(GLib.get_user_data_dir()) / 'hunshimowang'
COMP = APP / 'component'
ID = 'hunshimowang'
BUS_NAME = 'org.freedesktop.IBus.HunshiMowang'
ENTRY = ('ibus', ID)
UNIT = 'org.freedesktop.IBus.session.GNOME.service'
DROP = Path(GLib.get_user_config_dir()) / 'systemd/user' / (UNIT + '.d') / '70-hunshimowang.conf'
CACHE = Path(GLib.get_user_cache_dir()) / 'ibus/bus/registry'
GNOME = Gio.Settings.new('org.gnome.desktop.input-sources')
XML = COMP / (ID + '.xml')
SYSTEM = '/usr/share/ibus/component'
BASE_FILES = ('engine.py', 'lexicon.py', 'mo.svg', 'README.md', 'COPYING')
STAT_FILES = BASE_FILES + ('ranker.py', 'language.sqlite', 'MODEL.md')
NEURAL_FILES = ('neural_lm.py', 'hunshi_neural.so', 'syllables.json',
                'forward.nn', 'reverse.nn', 'neural.json')
SPELLING_FILES = ('spelling.py', 'spelling.bin')
ROBUST_FILES = ('robust.py', 'noisy_fwd.nn', 'noisy_rev.nn', 'noisy.json')
PHRASE_FILES = ('short_rank.py', 'phrase_prior.bin')
FILES_14 = STAT_FILES + NEURAL_FILES + SPELLING_FILES + ROBUST_FILES
FILES_150 = FILES_14 + PHRASE_FILES
FILES_151 = FILES_150 + ('usage.json',)
CONTEXT_FILES = ('context_lm.py', 'context.nn', 'context.json')
FILES_160 = FILES_151 + CONTEXT_FILES
DISCOURSE_FILES = ('discourse_lm.py', 'discourse.nn', 'discourse.json')
FILES_170 = FILES_160 + DISCOURSE_FILES
FILES_180 = FILES_170 + ('ngram.bin',)
CORE_FILES = ('desktop_core.py', 'core.json', 'dictionary.bin', 'lexical.bin')
FILES_200 = FILES_180 + CORE_FILES
FILES_210 = FILES_200 + ('lattice.bin', 'characters.json', 'english.txt')
# Only the byte-for-byte copies of the old v2.1.0 Python modules are
# eligible for cleanup. Never infer ownership from a file name alone.
RETIRED = {
    'ranker.py': (14517, '4a593679b2481fa69997b203731250c5a0657ce150ebaf4ba5aef0aa3b434c00'),
    'neural_lm.py': (11551, '83c4f24461a6e9086ea8928104dde8624b94173ba961a2ca8b143ca70515feb8'),
    'spelling.py': (5293, 'ad7adf37e23719cf581f6a75629d37f70c6f96b868d84fe6c2643813a1200fe0'),
    'robust.py': (7281, 'f57fd3d4a24d3b9ba107812577eec6e2c803c33e8a7cb514fd2564a2729e4818'),
    'short_rank.py': (20527, '73956a89dd3141d9bd489a8a6df2e9ab906fa23817d6e0e73daecd828653ca6c'),
    'context_lm.py': (6545, '1161187cf9ee4d911bfc1e6a9a9b7ce0070c7ad84b5dbf687dae8acfbee2e138'),
    'discourse_lm.py': (3373, '30974f27265f8f41dd80891cffb35a679cce382dff16848c41f609648f59eb55'),
}
FILES = tuple(name for name in FILES_210 if name not in RETIRED) + ('desktop.bin',)
# An older installation owns only the files that shipped with its version.
# Never replace or remove an unrelated file with a newly introduced name.
OWNED_FILES = {
    '1.0.0': BASE_FILES,
    '1.1.0': BASE_FILES,
    '1.2.0': STAT_FILES,
    '1.3.0': STAT_FILES + NEURAL_FILES,
    '1.3.1': STAT_FILES + NEURAL_FILES + SPELLING_FILES,
    '1.4.0': FILES_14,
    '1.5.0': FILES_150,
    '1.5.1': FILES_151,
    '1.6.0': FILES_160,
    '1.7.0': FILES_170,
    '1.8.0': FILES_180,
    '2.0.0': FILES_200,
    '2.1.0': FILES_210,
    '2.2.0': FILES,
}
MARK = '# Managed by HunshiMowang/manage.py'
SCHEMA = 'a(ss)'


def run(*cmd, env=None):
    result = subprocess.run(cmd, check=True, timeout=25, env=env, stdout=subprocess.PIPE)
    return result.stdout.decode().strip()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    f = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with f:
            f.write(data)
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def registry(data, *, system=False):
    tree = ET.fromstring(data)
    names = {e.text for e in tree.findall('.//engine/name')}
    if system and (ID in names or any(e.text == BUS_NAME for e in tree.findall('.//component/name'))):
        raise RuntimeError('Another IBus component already owns this engine or bus name')
    return names


def registered():
    return any(line.strip().partition(' - ')[0] == ID
               for line in run('ibus', 'list-engine').splitlines())


def active():
    try:
        return run('ibus', 'engine')
    except subprocess.CalledProcessError:
        return ''


def sources():
    return GNOME.get_value('sources').unpack()


def set_sources(values):
    if not GNOME.set_value('sources', GLib.Variant(SCHEMA, values)):
        raise RuntimeError('Unable to configure GNOME input sources')
    Gio.Settings.sync()


def restart(preferred):
    run('systemctl', '--user', 'restart', UNIT)
    for _ in range(60):
        time.sleep(.15)
        if active():
            break
    else:
        raise RuntimeError('IBus did not reconnect')
    time.sleep(.7)
    if preferred and active() != preferred:
        run('ibus', 'engine', preferred)


def cache(component_path, *, system=False):
    env = dict(os.environ, IBUS_COMPONENT_PATH=component_path)
    with tempfile.TemporaryDirectory(prefix='hsmw-registry-') as folder:
        path = str(Path(folder) / 'registry')
        run('ibus', 'write-cache', '--file=' + path, env=env)
        names = registry(run('ibus', 'read-cache', '--file=' + path, env=env), system=system)
        return Path(path).read_bytes(), names


def dropin(base):
    return (f'{MARK}\n# original: {base}\n[Service]\n'
            f'Environment="IBUS_COMPONENT_PATH={base}:{COMP}"\n'
            'ExecStartPre=-/usr/bin/ibus write-cache\n')


def check_paths(files):
    # Broken symlinks return false from exists(). Refuse these before any writes.
    for path in [*files, DROP, CACHE]:
        if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
            raise RuntimeError(f'Refusing to replace a symbolic link: {path}')
        if path.exists() and not path.is_file():
            raise RuntimeError(f'Expected a regular file: {path}')
    if COMP.exists() and any(f != XML for f in COMP.glob('*.xml')):
        raise RuntimeError(f'Unexpected IBus component in {COMP}')
    if not DROP.exists():
        if any(p.exists() for p in files):
            raise RuntimeError('Existing unowned files in the application directory')
        return (os.environ.get('IBUS_COMPONENT_PATH') or SYSTEM), ()

    installed = DROP.read_text()
    base = next((line.removeprefix('# original: ') for line in installed.splitlines()
                 if line.startswith('# original: ')), '')
    if not base or installed != dropin(base):
        raise RuntimeError('Unexpected systemd drop-in. No changes made.')
    owned = ()
    if XML.exists():
        doc = ET.parse(XML)
        if (doc.findtext('name') != BUS_NAME or doc.findtext('engines/engine/name') != ID
                or str(APP / 'engine.py') not in shlex.split(doc.findtext('exec') or '')):
            raise RuntimeError('The existing IBus XML belongs to another component')
        owned = OWNED_FILES.get(doc.findtext('version'), ())
    for name in FILES:
        if name not in owned and (APP / name).exists():
            raise RuntimeError(f'Existing unowned file in the application directory: {name}')
    return base, owned


def retire_modules(owned, before):
    # Check the old component's manifest as well as each file's actual
    # contents. Leave local edits, links and older unknown builds in place.
    for name, (size, digest) in RETIRED.items():
        if name not in owned:
            continue
        path = APP / name
        try:
            initial = path.lstat()
            if not S_ISREG(initial.st_mode) or initial.st_size != size:
                continue
            data = path.read_bytes()
            # Reading can update atime. Check identity and the change clock,
            # which also covers a concurrent write of the same file size.
            current = path.lstat()
            if ((current.st_dev, current.st_ino, current.st_ctime_ns) !=
                    (initial.st_dev, initial.st_ino, initial.st_ctime_ns)
                    or sha256(data).hexdigest() != digest):
                continue
        except FileNotFoundError:
            continue
        before[path] = data
        path.unlink()


def update(install, now):
    if os.geteuid() == 0:
        raise SystemExit('Run as the desktop user, without sudo.')
    files = [APP / name for name in FILES] + [XML]
    base, owned = check_paths(files)
    if not install and not DROP.exists():
        return
    if ':' in str(APP) or any(c in str(APP) + base for c in ('"', '\n', '\r', '%', '\\')):
        raise RuntimeError('Unsupported character in the component path')
    run('systemctl', '--user', 'is-active', UNIT)
    if not GNOME.is_writable('sources'):
        raise RuntimeError('GNOME input source settings are read-only')
    original = sources()
    original_active = active()
    preferred = original_active
    updated = list(original)
    if install:
        if not DROP.exists() and ENTRY in original:
            raise RuntimeError('An unowned GNOME input source has the same name')
        if ENTRY not in updated:
            updated.append(ENTRY)
    else:
        updated = [src for src in original if src != ENTRY]
        if not updated:
            raise RuntimeError('Keep another input source before removing this one')

    # Compare against a fresh scan. The cache on disk may include removed packages.
    proposed, baseline = cache(base, system=True)
    if not install and preferred == ID:
        preferred = ('libpinyin' if 'libpinyin' in baseline and ('ibus', 'libpinyin') in updated
                     else '')
    before = {p: p.read_bytes() if p.exists() else None for p in [*files, DROP, CACHE]}
    changed = refreshed = reloaded = False
    try:
        if install:
            for name in FILES:
                write(APP / name, (ROOT / name).read_bytes())
            template = (ROOT / 'ibus/hunshimowang.xml.in').read_text()
            write(XML, template.replace('@APPDIR@', escape(str(APP))).encode())
            proposed, names = cache(base + ':' + str(COMP))
            if names != baseline | {ID}:
                raise RuntimeError('Unexpected changes in the IBus registry')
            write(DROP, dropin(base).encode())
        else:
            DROP.unlink()
        write(CACHE, proposed)
        reloaded = True
        run('systemctl', '--user', 'daemon-reload')
        if now:
            refreshed = True
            restart(preferred)
            if registered() != install:
                raise RuntimeError('IBus did not load the expected component list')
        if sources() != original:
            raise RuntimeError('Input sources changed during installation. Retry.')
        if updated != original:
            changed = True
            set_sources(updated)
        time.sleep(.8)
        if sources() != updated:
            raise RuntimeError('GNOME did not keep the requested input source list')
        if now and preferred and active() != preferred:
            run('ibus', 'engine', preferred)
        # Retire the old modules last. Failed registration or a missing
        # model leaves the previous Python implementation usable.
        retire_modules(owned, before)
        if not install:
            for path in files:
                path.unlink(missing_ok=True)
    except (Exception, KeyboardInterrupt) as error:
        # Each recovery step is independent, including restoration of the engine
        # that was active before a failed uninstall, not its fallback engine.
        def recover(fn, *args):
            try:
                fn(*args)
            except Exception as failure:
                detail = f'Rollback failed: {failure}'
                if hasattr(error, 'add_note'):
                    error.add_note(detail)
                else:  # Python 3.10 on Ubuntu 22.04
                    error.__notes__ = getattr(error, '__notes__', []) + [detail]
                    print(detail, file=sys.stderr)

        def restore(path, data):
            if data is None:
                path.unlink(missing_ok=True)
            elif not path.exists() or path.read_bytes() != data:
                write(path, data)

        def restore_sources():
            # Preserve unrelated edits made in Settings while we were working.
            current = sources()
            if ENTRY in current and ENTRY not in original:
                set_sources([s for s in current if s != ENTRY])
            elif ENTRY not in current and ENTRY in original:
                current.insert(original.index(ENTRY), ENTRY)
                set_sources(current)

        for path, data in before.items():
            recover(restore, path, data)
        if changed:
            recover(restore_sources)
        if reloaded:
            recover(run, 'systemctl', '--user', 'daemon-reload')
        if refreshed:
            recover(restart, original_active)
        raise
    if not install:
        for folder in (COMP, APP, DROP.parent):
            with suppress(OSError):
                folder.rmdir()  # only empty directories
    print('GNOME:', sources())
    print('Active:', active())


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['install', 'uninstall', 'status'])
    parser.add_argument('--now', action='store_true', help='reconnect IBus in this session')
    args = parser.parse_args()
    if args.action == 'status':
        print('Installed:', XML.is_file() and DROP.is_file())
        print('GNOME:', sources())
        print('Active:', active())
        print('Registered:', registered())
    else:
        update(args.action == 'install', args.now)
