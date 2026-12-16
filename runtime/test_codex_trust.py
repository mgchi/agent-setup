import tempfile
import tomllib
import unittest
from pathlib import Path

from codex_trust import save_trust, trust_keys, with_trust
from context_store import Project


class CodexTrustTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.repo = self.root / 'main checkout'
        self.repo.mkdir()
        self.config = self.root / '.codex/config.toml'

    def decision(self, text: str, key: Path) -> str | None:
        return tomllib.loads(text).get('projects', {}).get(str(key), {}).get('trust_level')

    def test_a_project_is_looked_up_by_its_folders_and_their_main_checkout(self) -> None:
        worktree, loose = self.root / 'worktree', self.root / 'no repository'
        self.assertEqual(trust_keys([Project(slug='plain', roots=[self.repo], common_dirs=[self.repo / '.git'])]), [self.repo])
        self.assertEqual(trust_keys([Project(slug='linked', roots=[worktree], common_dirs=[self.repo / '.git'])]),
                         [worktree, self.repo])
        self.assertEqual(trust_keys([Project(slug='loose', roots=[loose])]), [loose])

    def test_one_decision_is_appended_and_the_rest_of_the_file_is_untouched(self) -> None:
        original = '# Keep this comment.\nmodel = "native"\n\n[features]\nhooks = true\n'
        edit = with_trust(original, [self.repo])
        self.assertEqual(edit.added, [self.repo])
        self.assertEqual(edit.skipped, [])
        self.assertTrue(edit.text.startswith(original))
        self.assertEqual(self.decision(edit.text, self.repo), 'trusted')
        again = with_trust(edit.text, [self.repo])
        self.assertEqual((again.text, again.added, again.skipped), (edit.text, [], []))

    def test_a_saved_decision_is_never_changed(self) -> None:
        other = self.root / 'other'
        original = f'[projects."{self.repo}"]\ntrust_level = "untrusted"\n\n[projects."{other}"]\ntrust_level = "trusted"\n'
        edit = with_trust(original, [self.repo, other])
        self.assertEqual((edit.text, edit.added, edit.skipped), (original, [], []))

    def test_an_entry_without_a_decision_gains_one_in_place(self) -> None:
        original = f'[projects."{self.repo}"]\nnote = "mine"\n\n[features]\nhooks = true\n'
        edit = with_trust(original, [self.repo])
        self.assertEqual(edit.added, [self.repo])
        saved = tomllib.loads(edit.text)
        self.assertEqual(saved['projects'][str(self.repo)], {'trust_level': 'trusted', 'note': 'mine'})
        self.assertEqual(saved['features'], {'hooks': True})

    def test_a_layout_it_cannot_extend_is_reported_and_left_alone(self) -> None:
        original = 'projects = { "/elsewhere" = { trust_level = "trusted" } }\n'
        edit = with_trust(original, [self.repo])
        self.assertEqual((edit.text, edit.added, edit.skipped), (original, [], [self.repo]))
        self.assertIn('was not saved', edit.notes(self.config)[0])

    def test_quotes_and_backslashes_in_a_path_survive(self) -> None:
        odd = self.root / 'a "quoted" \\ folder'
        edit = with_trust('', [odd])
        self.assertEqual(self.decision(edit.text, odd), 'trusted')

    def test_saving_writes_once_and_says_what_it_did(self) -> None:
        project = Project(slug='example', roots=[self.repo], common_dirs=[self.repo / '.git'])
        edit = save_trust(self.config, [project])
        self.assertEqual(self.decision(self.config.read_text(), self.repo), 'trusted')
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(edit.notes(self.config)), 1)
        self.assertIn(str(self.repo), edit.notes(self.config)[0])
        written = self.config.stat().st_mtime_ns
        again = save_trust(self.config, [project])
        self.assertEqual(again.notes(self.config), [])
        self.assertEqual(self.config.stat().st_mtime_ns, written)


if __name__ == '__main__':
    unittest.main()
