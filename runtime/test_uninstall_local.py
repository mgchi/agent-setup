import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tomlkit

import agent_context
import install_local
import migrate_local
import uninstall_local
from context_store import Memory, Project, Settings, atomic_text
from install_local import MAINTENANCE_LABEL, PreferenceSeed, install
from uninstall_local import uninstall

INSTRUCTIONS = ('.agents/AGENTS.md', '.codex/AGENTS.md', '.claude/CLAUDE.md')
KEPT = ('.config/agent-context/', 'context/', '.context-refresh/')


def tree(home: Path) -> dict[str, str | bytes]:
    found: dict[str, str | bytes] = {}
    for path in sorted(home.rglob('*')):
        name = str(path.relative_to(home))
        if path.is_symlink():
            found[name] = 'link to ' + os.readlink(path)
        elif path.is_file():
            found[name] = path.read_bytes()
    return found


class UninstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name).resolve()
        self.repo = self.home / 'repo'
        (self.repo / '.git').mkdir(parents=True)
        settings = Settings(context_root=self.home / 'context',
                            projects=[Project(slug='sample', roots=[self.repo], common_dirs=[self.repo / '.git'])])
        atomic_text(self.home / '.config/agent-context/settings.json', settings.model_dump_json())
        self.claude = self.home / '.claude/settings.json'
        self.hooks = self.home / '.codex/hooks.json'
        self.codex = self.home / '.codex/config.toml'
        self.runtime = self.home / '.local/share/agent-context'
        self.commands = [self.home / '.local/bin' / name for name in ('glow-up', 'agent-context')]
        self.written = {
            self.claude: json.dumps({'model': 'native-claude', 'hooks': {
                'PreToolUse': [{'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'existing-guard'}]}],
                'Stop': [{'hooks': [{'type': 'command', 'command': 'existing-stop'}]}]}}),
            self.hooks: json.dumps({'hooks': {'Stop': [{'hooks': [{'type': 'command', 'command': 'existing-codex-stop'}]}]}}),
            self.codex: '# Retain this comment.\nmodel = "native-codex"\n',
            self.home / '.agents/AGENTS.md': '# Personal rules\n\nKeep my existing rules.\n',
            self.home / '.codex/AGENTS.md': 'Keep native Codex instructions.\n',
            self.home / '.claude/CLAUDE.md': 'Keep native Claude instructions.\n',
        }
        for path, text in self.written.items():
            atomic_text(path, text)
        prompt = 'I prefer concise responses.'
        seed = PreferenceSeed(prompt=prompt, memories=[Memory(
            key='style', kind='preference', scope='personal', text='Use concise responses.', evidence=prompt,
            source='initial-user-preferences')])
        atomic_text(self.home / 'seed.json', seed.model_dump_json())
        self.before_install = tree(self.home)
        install(self.home, seed_path=self.home / 'seed.json')
        # The shell installer creates the Python environment inside the runtime folder.
        atomic_text(self.runtime / '.venv/bin/python', '#!/bin/sh\n')

    def assert_uninstalled(self) -> None:
        for path in (self.claude, self.hooks):
            self.assertEqual(json.loads(path.read_text()), json.loads(self.written[path]))
        for relative in INSTRUCTIONS:
            self.assertEqual((self.home / relative).read_text(), self.written[self.home / relative])
        gone = [self.runtime, *self.commands, self.home / '.claude/skills/context-workflow',
                self.home / '.claude/skills/project-context', self.home / '.agents/skills/context-workflow',
                self.home / '.agents/skills/project-context', self.home / '.context-refresh/refresh.sh',
                self.home / f'Library/LaunchAgents/{MAINTENANCE_LABEL}.plist']
        self.assertEqual([str(path) for path in gone if path.exists() or path.is_symlink()], [])
        self.assertEqual(list((self.home / '.local/share').iterdir()), [])
        # A file a later installer adds must be removed here or kept on purpose.
        self.assertEqual([name for name in tree(self.home) if name not in self.before_install and not name.startswith(KEPT)], [])
        kept = [self.home / '.config/agent-context/settings.json', self.home / 'context/local/personal.md',
                self.home / 'context/local/state.sqlite3', self.home / '.context-refresh/prompt.md']
        self.assertEqual([str(path) for path in kept if not path.is_file()], [])
        codex = tomlkit.parse(self.codex.read_text())
        self.assertEqual(codex['projects'][str(self.repo)]['trust_level'], 'trusted')
        self.assertIn('# Retain this comment.', self.codex.read_text())
        # Nothing outside the kept settings and context folders still points at the removed command.
        leftovers = [name for name, content in tree(self.home).items()
                     if not name.startswith(('.config/agent-context/', 'context/')) and isinstance(content, bytes)
                     and (b'.local/bin/agent-context' in content or b'agent-context-workflow' in content)]
        self.assertEqual(leftovers, [])

    def test_a_preview_names_what_goes_and_what_stays_and_changes_nothing(self) -> None:
        before = tree(self.home)
        removal = uninstall(self.home)
        self.assertEqual(tree(self.home), before)
        self.assertFalse(removal.applied)
        self.assertEqual(set(removal.edits), {str(self.claude), str(self.hooks), *(str(self.home / name) for name in INSTRUCTIONS)})
        for path in (self.runtime, *self.commands):
            self.assertIn(str(path), removal.removes)
        for path in (self.home / '.config/agent-context', self.home / 'context'):
            self.assertIn(str(path), removal.keeps)

    def test_applying_removes_glow_up_and_returns_edited_files_to_their_earlier_content(self) -> None:
        removal = uninstall(self.home, apply=True)
        self.assertTrue(removal.applied)
        self.assert_uninstalled()
        saved = json.loads((Path(removal.backup_directory) / 'manifest.json').read_text())
        self.assertEqual({record['path'] for record in saved['paths']}, set(removal.edits))

    def test_a_second_run_finds_nothing_to_remove(self) -> None:
        uninstall(self.home, apply=True)
        before = tree(self.home)
        again = uninstall(self.home, apply=True)
        self.assertEqual((again.edits, again.removes, again.backup_directory), ([], [], ''))
        self.assertEqual(tree(self.home), before)

    def test_a_run_that_dies_while_deleting_finishes_on_the_next_run(self) -> None:
        with patch.object(uninstall_local.shutil, 'rmtree', side_effect=OSError('disk error')), self.assertRaises(OSError):
            uninstall(self.home, apply=True)
        # The half-deleted runtime never stays at the path a new installation needs.
        self.assertFalse(self.runtime.exists())
        uninstall(self.home, apply=True)
        self.assert_uninstalled()

    def test_a_failed_edit_puts_every_file_back_and_keeps_the_command(self) -> None:
        before = tree(self.home)
        writes = []

        def fail_on_second(path: Path, text: str) -> None:
            writes.append(path)
            if len(writes) == 2:
                raise OSError('disk error')
            atomic_text(path, text)

        with patch.object(migrate_local, 'atomic_text', side_effect=fail_on_second), self.assertRaises(OSError):
            uninstall(self.home, apply=True)
        after = tree(self.home)
        backups = {name for name in after if name.startswith('.config/agent-context/backups/')}
        self.assertEqual({name: content for name, content in after.items() if name not in backups or name in before}, before)

    def test_a_project_skill_you_changed_is_kept(self) -> None:
        skill = self.home / '.claude/skills/project-context/SKILL.md'
        atomic_text(skill, 'My own project skill.\n')
        removal = uninstall(self.home, apply=True)
        self.assertEqual(skill.read_text(), 'My own project skill.\n')
        self.assertTrue((self.home / '.agents/skills/project-context').is_symlink())
        self.assertIn(str(skill), removal.keeps)

    def test_a_command_file_that_is_not_glow_up_is_kept(self) -> None:
        other = '#!/bin/sh\necho another tool\n'
        atomic_text(self.commands[0], other)
        removal = uninstall(self.home, apply=True)
        self.assertEqual(self.commands[0].read_text(), other)
        self.assertFalse(self.commands[1].exists())
        self.assertNotIn(str(self.commands[0]), removal.removes)

    def test_another_tools_hook_in_the_same_group_stays(self) -> None:
        settings = json.loads(self.claude.read_text())
        settings['hooks']['SessionStart'][-1]['hooks'].append({'type': 'command', 'command': 'another-tool'})
        atomic_text(self.claude, json.dumps(settings))
        uninstall(self.home, apply=True)
        self.assertEqual(json.loads(self.claude.read_text())['hooks']['SessionStart'],
                         [{'hooks': [{'type': 'command', 'command': 'another-tool'}]}])

    @unittest.skipUnless(sys.platform == 'darwin', 'The cleanup job is a macOS launch agent.')
    def test_the_cleanup_job_stops_before_its_file_goes(self) -> None:
        plist = self.home / f'Library/LaunchAgents/{MAINTENANCE_LABEL}.plist'
        stopped = []

        def stop(*arguments: str) -> None:
            stopped.append((arguments, plist.exists()))

        with patch('uninstall_local.Path.home', return_value=self.home), patch.object(
                uninstall_local, 'loaded_maintenance', return_value={MAINTENANCE_LABEL}), patch.object(
                uninstall_local, 'require_maintenance', side_effect=stop):
            uninstall(self.home, apply=True)
        self.assertEqual(stopped, [(('bootout', f'gui/{os.getuid()}/{MAINTENANCE_LABEL}'), True)])
        self.assertFalse(plist.exists())

    def test_an_isolated_home_never_calls_launchctl(self) -> None:
        with patch.object(install_local, 'maintenance_command', side_effect=AssertionError('launchctl was called')):
            uninstall(self.home, apply=True)
        self.assert_uninstalled()

    def test_settings_that_cannot_be_read_do_not_block_removal(self) -> None:
        atomic_text(self.home / '.config/agent-context/settings.json', '{"context_root": ')
        removal = uninstall(self.home, apply=True)
        self.assertFalse(self.runtime.exists())
        self.assertEqual([path for path in self.commands if path.exists()], [])
        self.assertIn('settings file could not be read', ' '.join(removal.notes))

    def test_a_file_it_cannot_edit_safely_stops_it_before_any_change(self) -> None:
        rules = self.home / '.claude/CLAUDE.md'
        atomic_text(rules, rules.read_text() + '<!-- agent-context-workflow:start -->\n')
        before = tree(self.home)
        status, said = self.run_command('uninstall', '--apply')
        self.assertEqual((status, tree(self.home)), (1, before))
        self.assertIn(str(rules), said)

    def run_command(self, *arguments: str) -> tuple[int, str]:
        said = io.StringIO()
        argv = ['glow-up', '--settings', str(self.home / '.config/agent-context/settings.json'), *arguments]
        with patch('sys.argv', argv), patch('agent_context.installed_cli', return_value=self.commands[0]), \
                contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            status = agent_context.main()
        return status, said.getvalue()

    def test_the_command_previews_by_default_and_removes_with_apply(self) -> None:
        before = tree(self.home)
        status, said = self.run_command('uninstall')
        self.assertEqual((status, tree(self.home)), (0, before))
        self.assertIn(str(self.runtime), said)
        self.assertIn('glow-up uninstall --apply', said)
        status, said = self.run_command('uninstall', '--apply')
        self.assertEqual(status, 0)
        self.assert_uninstalled()
        self.assertIn(str(self.home / 'context'), said)


class SharedInstructionTests(unittest.TestCase):
    def test_instruction_files_that_link_to_one_shared_file_keep_their_links(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve()
            shared = home / '.agents/AGENTS.md'
            atomic_text(shared, 'Shared rules.\n')
            for relative in ('.codex/AGENTS.md', '.claude/CLAUDE.md'):
                (home / relative).parent.mkdir(parents=True)
                (home / relative).symlink_to(shared)
            install(home)
            self.assertIn('agent-context-workflow', shared.read_text())
            uninstall(home, apply=True)
            self.assertEqual(shared.read_text(), 'Shared rules.\n')
            for relative in ('.codex/AGENTS.md', '.claude/CLAUDE.md'):
                self.assertEqual((home / relative).resolve(), shared)

    def test_a_home_whose_name_needs_quoting_is_cleaned_up(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve() / "o'brien home"
            install(home)
            uninstall(home, apply=True)
            left = [name for name in tree(home) if not name.startswith(KEPT)]
            self.assertEqual(sorted(left), sorted(['.claude/settings.json', '.codex/hooks.json', '.codex/config.toml', *INSTRUCTIONS]))
            self.assertEqual([json.loads((home / name).read_text()) for name in ('.claude/settings.json', '.codex/hooks.json')], [{}, {}])


if __name__ == '__main__':
    unittest.main()
