"""No desktop calls. Every test has fake GNOME, IBus and systemd state."""
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[1] / 'manage.py'
ORIGINAL = [('xkb', 'us'), ('ibus', 'libpinyin')]
ROBUST_FILES = ('noisy_fwd.nn', 'noisy_rev.nn', 'noisy.json')
PHRASE_FILES = ('phrase_prior.bin',)
USAGE_FILES = ('usage.json',)
NATIVE_FILES = ('desktop.bin',)
RETIRED = {'ranker.py', 'neural_lm.py', 'spelling.py', 'robust.py', 'short_rank.py',
           'context_lm.py', 'discourse_lm.py'}
LOCAL_FILES = ('lattice.bin', 'characters.json', 'english.txt') + NATIVE_FILES
CORE_FILES = ('desktop_core.py', 'core.json', 'dictionary.bin', 'lexical.bin') + LOCAL_FILES
LOOKUP_FILES = ('ngram.bin',) + CORE_FILES
DISCOURSE_FILES = ('discourse.nn', 'discourse.json') + LOOKUP_FILES
CONTEXT_FILES = ('context.nn', 'context.json') + DISCOURSE_FILES


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='hsmw-manage-')
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name) / 'desktop'
        self.sources = ORIGINAL.copy()
        self.engines = ['libpinyin', 'other']
        self.active = 'libpinyin'
        self.component = 'org.freedesktop.IBus.Other'
        gnome = Mock()
        gnome.is_writable.return_value = True
        gnome.get_value.side_effect = lambda key: SimpleNamespace(unpack=lambda: self.sources.copy())
        gnome.set_value.side_effect = self.save
        glib = SimpleNamespace(get_user_data_dir=lambda: root / 'data',
                               get_user_config_dir=lambda: root / 'config',
                               get_user_cache_dir=lambda: root / 'cache',
                               Variant=lambda schema, values: values)
        gio = SimpleNamespace(Settings=SimpleNamespace(new=lambda key: gnome, sync=lambda: None))
        spec = importlib.util.spec_from_file_location('manage', SOURCE)
        self.m = m = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'gi.repository': SimpleNamespace(Gio=gio, GLib=glib)}):
            spec.loader.exec_module(m)
        # Use the actual registration template and tiny, distinct package
        # files. Model loading and validation belong to verify_models.py.
        m.ROOT = Path(temp.name) / 'package'
        template = 'ibus/hunshimowang.xml.in'
        m.write(m.ROOT / template, (SOURCE.parent / template).read_bytes())
        for name in m.FILES:
            m.write(m.ROOT / name, b'new ' + name.encode())
        self.assertEqual(set(m.RETIRED), RETIRED)
        for name in RETIRED:
            old = b'previous ' + name.encode()
            m.RETIRED[name] = (len(old), sha256(old).hexdigest())
        m.os = SimpleNamespace(geteuid=lambda: 1000, environ={}, replace=os.replace)
        m.time = SimpleNamespace(sleep=lambda _: None)
        m.run = Mock(side_effect=self.run_command)
        m.print = lambda *args, **kwargs: None

    def save(self, key, values):
        self.sources = list(values)
        return True

    def run_command(self, *args, env=None):
        m = self.m
        if args[:2] == ('systemctl', '--user'):
            if args[2] == 'restart':
                # IBus may reconnect on the first keyboard, so the installer
                # must explicitly restore the previously active engine.
                self.active = 'xkb:us::eng'
            return ''
        if args[:2] == ('ibus', 'engine'):
            if len(args) > 2:
                self.active = args[2]
            return self.active
        if args == ('ibus', 'list-engine'):
            return ('  prefix-hunshimowang - Other\n' +
                    ('  hunshimowang - 混世魔王\n' if m.DROP.exists() else ''))
        if args[:2] == ('ibus', 'write-cache'):
            extra = str(m.COMP) in env['IBUS_COMPONENT_PATH'].split(':')
            ids = self.engines + ([m.ID] if extra and m.XML.exists() else [])
            markup = ''.join(f'<engine><name>{x}</name></engine>' for x in ids)
            Path(args[2].split('=', 1)[1]).write_text(
                f'<cache><component><name>{self.component}</name>{markup}</component></cache>')
            return ''
        if args[:2] == ('ibus', 'read-cache'):
            return Path(args[2].split('=', 1)[1]).read_text()
        raise AssertionError(args)

    def snapshot(self):
        return {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def previous_install(self, version):
        m = self.m
        xml = m.ET.parse(m.ROOT / 'ibus/hunshimowang.xml.in').getroot()
        xml.find('version').text = version
        xml.find('exec').text = xml.findtext('exec').replace('@APPDIR@', str(m.APP))
        m.write(m.XML, m.ET.tostring(xml))
        m.write(m.DROP, m.dropin(m.SYSTEM).encode())
        m.write(m.CACHE, b'previous cache')
        for name in m.OWNED_FILES[version]:
            m.write(m.APP / name, b'previous ' + name.encode())
        self.sources = ORIGINAL + [m.ENTRY]
        self.active = m.ID

    def check_upgrade(self, version, added):
        m = self.m
        self.previous_install(version)
        m.update(True, True)
        self.assertEqual(m.ET.parse(m.XML).findtext('version'), '2.2.0')
        self.assertEqual(self.active, m.ID)
        self.assertEqual(self.sources, ORIGINAL + [m.ENTRY])
        self.assertEqual(set(m.FILES) - set(m.OWNED_FILES[version]), set(added))
        self.assertFalse(any((m.APP / name).exists() for name in RETIRED))
        for name in added:
            self.assertEqual((m.APP / name).read_bytes(), (m.ROOT / name).read_bytes())
        m.update(False, False)
        self.assertFalse(any((m.APP / name).exists() for name in added))

    def test_upgrade_from_131(self):
        self.check_upgrade('1.3.1', ROBUST_FILES + PHRASE_FILES + USAGE_FILES + CONTEXT_FILES)

    def test_upgrade_from_140(self):
        self.check_upgrade('1.4.0', PHRASE_FILES + USAGE_FILES + CONTEXT_FILES)

    def test_upgrade_from_150(self):
        self.check_upgrade('1.5.0', USAGE_FILES + CONTEXT_FILES)

    def test_upgrade_from_151(self):
        self.check_upgrade('1.5.1', CONTEXT_FILES)

    def test_upgrade_from_160(self):
        self.check_upgrade('1.6.0', DISCOURSE_FILES)

    def test_failed_upgrade_restores_160(self):
        self.check_failed_upgrade('1.6.0')

    def test_upgrade_from_170(self):
        self.check_upgrade('1.7.0', LOOKUP_FILES)

    def test_failed_upgrade_restores_170(self):
        self.check_failed_upgrade('1.7.0')

    def test_upgrade_from_180(self):
        self.check_upgrade('1.8.0', CORE_FILES)

    def test_failed_upgrade_restores_180(self):
        self.check_failed_upgrade('1.8.0')

    def test_upgrade_from_210(self):
        self.assertEqual(set(self.m.OWNED_FILES['2.1.0']) - set(self.m.FILES), RETIRED)
        self.check_upgrade('2.1.0', NATIVE_FILES)

    def test_failed_upgrade_restores_210(self):
        self.check_failed_upgrade('2.1.0')

    def test_failed_retirement_rolls_back(self):
        m = self.m
        self.previous_install('2.1.0')
        before = self.snapshot()
        original_unlink = Path.unlink

        def fail_second(path, *args, **kwargs):
            if path == m.APP / 'neural_lm.py':
                self.assertFalse((m.APP / 'ranker.py').exists())
                raise PermissionError('simulated cleanup failure')
            return original_unlink(path, *args, **kwargs)

        with patch.object(Path, 'unlink', fail_second), self.assertRaises(PermissionError):
            m.update(True, True)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.active, m.ID)
        self.assertEqual(self.sources, ORIGINAL + [m.ENTRY])

    def test_retirement_preserves_unknown_files_and_links(self):
        m = self.m
        self.previous_install('2.1.0')
        edited = m.APP / 'ranker.py'
        changed = b'modified ' + edited.name.encode()
        self.assertEqual(edited.stat().st_size, len(changed))
        edited.write_bytes(changed)
        target = self.root / 'local-file'
        link = m.APP / 'neural_lm.py'
        link.rename(target)
        link.symlink_to(target)
        m.update(True, True)
        m.update(False, True)
        self.assertEqual(edited.read_bytes(), changed)
        self.assertTrue(link.is_symlink())
        self.assertEqual(target.read_bytes(), b'previous neural_lm.py')

    def test_retirement_requires_old_version_ownership(self):
        m = self.m
        self.previous_install('1.6.0')
        path = m.APP / 'discourse_lm.py'
        path.write_bytes(b'previous discourse_lm.py')
        m.update(True, True)
        m.update(True, True)
        m.update(False, True)
        self.assertEqual(path.read_bytes(), b'previous discourse_lm.py')

    def test_upgrade_from_200(self):
        self.check_upgrade('2.0.0', LOCAL_FILES)

    def test_failed_upgrade_restores_200(self):
        self.check_failed_upgrade('2.0.0')

    def test_incomplete_package_restores_200_before_reload(self):
        m = self.m
        self.previous_install('2.0.0')
        before = self.snapshot()
        for name in LOCAL_FILES:
            with self.subTest(name=name):
                missing = m.ROOT / name
                data = missing.read_bytes()
                missing.unlink()
                with self.assertRaises(FileNotFoundError):
                    m.update(True, True)
                self.assertEqual(before, self.snapshot())
                self.assertEqual(self.active, m.ID)
                self.assertEqual(self.sources, ORIGINAL + [m.ENTRY])
                missing.write_bytes(data)
        self.assertFalse(any(c.args[:3] == ('systemctl', '--user', 'daemon-reload')
                             for c in m.run.call_args_list))

    def check_failed_upgrade(self, version):
        m = self.m
        self.previous_install(version)
        before = self.snapshot()
        with patch.object(m, 'registered', return_value=False):
            with self.assertRaisesRegex(RuntimeError, 'expected component'):
                m.update(True, True)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.active, m.ID)
        self.assertEqual(self.sources, ORIGINAL + [m.ENTRY])

    def test_failed_upgrade_restores_131(self):
        self.check_failed_upgrade('1.3.1')

    def test_failed_upgrade_restores_140(self):
        self.check_failed_upgrade('1.4.0')

    def test_failed_upgrade_restores_150(self):
        self.check_failed_upgrade('1.5.0')

    def test_failed_upgrade_restores_151(self):
        self.check_failed_upgrade('1.5.1')

    def test_new_names_are_not_owned_by_older_installations(self):
        m = self.m
        for version, names in [('1.1.0', ('language.sqlite',)),
                               ('1.2.0', ('neural.json',)),
                               ('1.3.0', ('spelling.bin',)),
                               ('1.3.1', ROBUST_FILES + PHRASE_FILES + USAGE_FILES + CONTEXT_FILES),
                               ('1.4.0', PHRASE_FILES + USAGE_FILES + CONTEXT_FILES),
                               ('1.5.0', USAGE_FILES + CONTEXT_FILES),
                               ('1.5.1', CONTEXT_FILES),
                               ('1.6.0', DISCOURSE_FILES),
                               ('1.7.0', LOOKUP_FILES),
                               ('1.8.0', CORE_FILES),
                               ('2.0.0', LOCAL_FILES),
                               ('2.1.0', NATIVE_FILES)]:
            self.previous_install(version)
            for name in names:
                foreign = m.APP / name
                foreign.write_bytes(b'unrelated file')
                before = self.snapshot()
                for install in (True, False):
                    with self.subTest(version=version, name=name, install=install):
                        with self.assertRaisesRegex(RuntimeError, 'unowned file'):
                            m.update(install, True)
                        self.assertEqual(self.snapshot(), before)
                        self.assertFalse(m.run.called)
                foreign.unlink()

    def test_install_upgrade_and_uninstall(self):
        m = self.m
        m.update(True, True)
        m.update(True, False)
        self.assertEqual(self.sources, ORIGINAL + [m.ENTRY])
        self.assertEqual(self.active, 'libpinyin')
        self.assertTrue(m.registered())
        extra = m.APP / 'my-notes'
        extra.write_text('leave me')
        self.active = m.ID
        m.update(False, True)
        self.assertFalse(m.registered())
        self.assertEqual(self.active, 'libpinyin')
        self.assertEqual(self.sources, ORIGINAL)
        self.assertEqual(extra.read_text(), 'leave me')
        self.assertFalse(m.DROP.exists())

    def test_install_and_uninstall_without_libpinyin(self):
        m = self.m
        self.engines = ['other']
        original = [('xkb', 'us'), ('ibus', 'other')]
        self.sources = original.copy()
        self.active = 'other'
        m.update(True, True)
        self.assertEqual(self.sources, original + [m.ENTRY])
        self.assertEqual(self.active, 'other')
        self.assertEqual(m.registry(m.CACHE.read_bytes()), {'other', m.ID})
        for name in LOCAL_FILES:
            self.assertEqual((m.APP / name).read_bytes(), (m.ROOT / name).read_bytes())
        m.update(False, True)
        self.assertEqual(self.sources, original)
        self.assertEqual(self.active, 'other')
        self.assertEqual(m.registry(m.CACHE.read_bytes()), {'other'})
        self.assertFalse(any((m.APP / name).exists() for name in LOCAL_FILES))

    def test_keyboard_only_desktop(self):
        m = self.m
        self.engines = []
        self.sources = [('xkb', 'us')]
        self.active = 'xkb:us::eng'
        m.update(True, True)
        self.assertEqual(self.sources, [('xkb', 'us'), m.ENTRY])
        self.assertEqual(self.active, 'xkb:us::eng')
        self.active = m.ID
        m.update(False, True)
        self.assertEqual(self.sources, [('xkb', 'us')])
        self.assertEqual(self.active, 'xkb:us::eng')

    def test_foreign_xml(self):
        m = self.m
        m.write(m.XML, b'not ours')
        with self.assertRaises(RuntimeError):
            m.update(True, False)
        self.assertEqual(self.snapshot(), {m.XML: b'not ours'})

    def test_symlinks_including_dangling_links(self):
        m = self.m
        for link in [m.APP, m.XML, m.APP / 'engine.py', m.CACHE, m.DROP]:
            with self.subTest(link=link):
                link.parent.mkdir(exist_ok=True, parents=True)
                link.symlink_to(self.root / 'unrelated')
                with self.assertRaises(RuntimeError):
                    m.update(True, False)
                self.assertTrue(link.is_symlink())
                link.unlink()

    def test_external_engine_or_bus_name(self):
        m = self.m
        self.engines.append(m.ID)
        with self.assertRaises(RuntimeError):
            m.update(True, False)
        self.engines.pop()
        self.component = m.BUS_NAME
        with self.assertRaises(RuntimeError):
            m.update(True, False)
        self.assertFalse(self.snapshot())

    def test_foreign_gnome_entry(self):
        self.sources.append(self.m.ENTRY)
        with self.assertRaises(RuntimeError):
            self.m.update(True, True)
        self.assertEqual(self.sources, ORIGINAL + [self.m.ENTRY])
        self.assertFalse(self.snapshot())

    def test_uninstall_with_stale_cache(self):
        m = self.m
        m.update(True, False)
        self.engines = ['other']
        m.CACHE.write_bytes(b'old removed registrations')
        m.update(False, False)
        self.assertEqual(self.sources, ORIGINAL)
        self.assertFalse(m.XML.exists())
        self.assertNotIn(b'hunshimowang', m.CACHE.read_bytes())

    def test_concurrent_change_keeps_unrelated_sources(self):
        m = self.m
        other = ('xkb', 'fr')
        def concurrent_edit(key, values):
            self.save(key, values)
            if m.ENTRY in values:
                self.sources.append(other)
            return True
        m.GNOME.set_value.side_effect = concurrent_edit
        with self.assertRaisesRegex(RuntimeError, 'did not keep'):
            m.update(True, False)
        self.assertEqual(self.sources, ORIGINAL + [other])
        self.assertFalse(self.snapshot())

    def test_failed_gnome_write_after_restart(self):
        m = self.m
        m.write(m.CACHE, b'old cache')
        before = self.snapshot()
        m.GNOME.set_value.side_effect = lambda *_: False
        with self.assertRaisesRegex(RuntimeError, 'configure GNOME'):
            m.update(True, True)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.sources, ORIGINAL)
        self.assertEqual(m.GNOME.set_value.call_count, 1)

    def test_failed_recovery_step_does_not_block_file_restoration(self):
        m = self.m
        def fail_after_change(key, value):
            self.save(key, value)
            raise RuntimeError('test write failed')
        m.GNOME.set_value.side_effect = fail_after_change
        with self.assertRaisesRegex(RuntimeError, 'test write failed') as raised:
            m.update(True, True)
        self.assertIn('Rollback failed', raised.exception.__notes__[0])
        self.assertFalse(self.snapshot())
        self.assertEqual(self.sources, ORIGINAL)

    def test_uninstall_failure_restores_active_engine(self):
        m = self.m
        m.update(True, False)
        self.active = m.ID
        before = self.snapshot()
        original_unlink = Path.unlink

        def fail_second(path, *args, **kwargs):
            if path == m.APP / 'lexicon.py':
                raise PermissionError('simulated removal failure')
            return original_unlink(path, *args, **kwargs)

        with patch.object(Path, 'unlink', fail_second):
            with self.assertRaises(PermissionError):
                m.update(False, True)
        self.assertEqual(self.active, m.ID)
        self.assertEqual(self.sources, ORIGINAL + [m.ENTRY])
        self.assertEqual(self.snapshot(), before)
        m.update(False, True)
        self.assertEqual(self.sources, ORIGINAL)


if __name__ == '__main__':
    unittest.main()
