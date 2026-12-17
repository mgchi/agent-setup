"""The documentation names commands that parse, current defaults and files that exist."""

import contextlib
import io
import json
import re
import shlex
import subprocess
import sys
import unittest
from pathlib import Path

from agent_context import VERSION, parser
from context_store import Settings
from operating_config import option_catalog

ROOT = Path(__file__).parent.parent
PAGES = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "SECURITY.md", ROOT / "CODE_OF_CONDUCT.md", ROOT / "CHANGELOG.md",
         ROOT / "evals/README.md", *sorted((ROOT / "docs").glob("*.md")), *sorted((ROOT / "experiments").glob("*.md"))]


def shown(default: str | int | float | bool | list[str] | None) -> str:
    if default in (None, ""):
        return "none"
    if isinstance(default, float) and default.is_integer():
        default = int(default)
    return json.dumps(default).strip('"')


class DocumentationTests(unittest.TestCase):
    def test_every_command_in_a_shell_example_parses(self) -> None:
        checked = 0
        for page in PAGES:
            for block in re.findall(r"```sh\n(.*?)```", page.read_text(), re.DOTALL):
                for line in block.replace("\\\n", " ").splitlines():
                    words = shlex.split(line, comments=True)
                    if not words or Path(words[0]).name != "glow-up":
                        continue
                    checked += 1
                    with self.subTest(page=page.name, line=line.strip()), contextlib.redirect_stderr(io.StringIO()):
                        try:
                            parser().parse_args(words[1:])
                        except SystemExit:
                            self.fail("The documented command does not parse.")
        self.assertGreater(checked, 20)

    def test_settings_page_lists_every_operating_key_with_its_default(self) -> None:
        rows = [line for line in (ROOT / "docs/settings.md").read_text().splitlines() if line.startswith("| `")]
        families = {"adviser_concurrency": "adviser_concurrency.<provider>", "adviser_cooldowns": "adviser_cooldowns.<kind>"}
        for key, option in option_catalog(Settings(), {}).items():
            family, _, rest = key.partition(".")
            name = families.get(family, key)
            if key.startswith("refresh.sources."):
                name = "refresh.sources.<name>." + key.rsplit(".", 1)[1]
            default = f"{rest} {shown(option.default)}" if family == "adviser_cooldowns" else shown(option.default)
            with self.subTest(key=key):
                row = next((line for line in rows if line.startswith(f"| `{name}` |")), "")
                self.assertRegex(row, rf"(?<![\w.-]){re.escape(default)}(?![\w.-])")

    def test_relative_links_point_at_files_in_the_repository(self) -> None:
        for page in PAGES:
            for target in re.findall(r"\]\(([^)#\s]+)", page.read_text()):
                if "://" in target:
                    continue
                with self.subTest(page=page.name, target=target):
                    self.assertTrue((page.parent / target).exists())

    def release_notes(self, tag: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(ROOT / "scripts/release-notes"), tag], capture_output=True, text=True, check=False)

    def test_changelog_leads_with_the_version_the_command_prints(self) -> None:
        first = re.search(r"^## (\S+)", (ROOT / "CHANGELOG.md").read_text(), re.MULTILINE)
        self.assertEqual(first.group(1) if first else "", VERSION)

    def test_release_notes_come_from_the_changelog_entry_for_the_tag(self) -> None:
        notes = self.release_notes(f"v{VERSION}")
        self.assertEqual(notes.returncode, 0, notes.stderr)
        self.assertIn("- ", notes.stdout)
        self.assertNotIn("## ", notes.stdout.replace("### ", ""))
        self.assertNotEqual(self.release_notes("v0.0.0").returncode, 0)

    def test_release_notes_keep_each_paragraph_and_item_on_one_line(self) -> None:
        # GitHub shows a release's line breaks as written, so a wrapped changelog line would break mid-sentence.
        lines = self.release_notes(f"v{VERSION}").stdout.splitlines()
        wrapped = [after for before, after in zip(lines, lines[1:]) if before.strip() and after.strip() and not after.startswith("- ")]
        self.assertEqual(wrapped, [])
