"""Remove what the installer added. Settings, backups, notes and saved memory stay."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel

import migrate_local
from context_store import Settings, linked_path, lock
from install_local import (CLIENTS, INSTRUCTION_FILES, MAINTENANCE_LABEL, SECTION, backup_paths, existing_text, hook_cli, hook_command,
                           loaded_maintenance, remove_sections, require_maintenance, shared_instruction_link, skill_alias, template)
from tool_privacy import COMMANDS

LEFTOVER = 'agent-context.removing-'


class Removal(BaseModel):
    edits: list[str] = []
    removes: list[str] = []
    keeps: list[str] = []
    notes: list[str] = []
    backup_directory: str = ''
    applied: bool = False


class Plan(BaseModel):
    changes: list[migrate_local.Change]
    removals: list[Path]
    keeps: list[Path]
    notes: list[str]

    def removal(self, *, applied: bool, backup_directory: str = '') -> Removal:
        return Removal(edits=[str(change.path) for change in self.changes], removes=[str(path) for path in self.removals],
                       keeps=[str(path) for path in self.keeps], notes=self.notes, backup_directory=backup_directory, applied=applied)


def without_hooks(text: str, commands: list[str]) -> str:
    cleaned = migrate_local.remove_hooks(text, commands)
    if cleaned == text:
        return text
    before, document = json.loads(text)['hooks'], json.loads(cleaned)
    hooks = document['hooks']
    for event in [event for event, groups in hooks.items() if not groups and before[event]]:
        del hooks[event]
    if not hooks:
        del document['hooks']
    return json.dumps(document, indent=2, ensure_ascii=False) + '\n'


def without_section(text: str) -> str:
    cleaned = remove_sections(text, [SECTION])
    if cleaned == text:
        return text
    return cleaned.rstrip() + '\n' if cleaned.strip() else ''


def runs(path: Path, script: Path) -> bool:
    """Whether this launcher is one the installer wrote for that runtime script."""
    if path.is_symlink() or not path.is_file():
        return False
    with path.open('rb') as source:
        return shlex.quote(str(script)).encode() in source.read(8192)


def saved_settings(home: Path) -> Settings | None:
    try:
        text = existing_text(home / '.config/agent-context/settings.json')
        return Settings.model_validate_json(text) if text else None
    except ValueError:
        return None


def build_plan(home: Path) -> Plan:
    runtime = home / '.local/share/agent-context'
    config = home / '.config/agent-context'
    settings = saved_settings(home)
    notes = []
    if settings is None and (config / 'settings.json').exists():
        notes.append('The settings file could not be read, so the default context and refresh folders were assumed.')
    context_root = settings.context_root if settings else home / 'context'
    refresh_root = (settings.refresh.resource_root if settings else None) or home / '.context-refresh'

    commands = [hook_command(hook_cli(home), client) for client in CLIENTS]
    instructions = [home / relative for relative in INSTRUCTION_FILES]
    canonical = [path for path in instructions if not linked_path(path)]
    edited = [(home / '.claude/settings.json', lambda text: without_hooks(text, commands)),
              (home / '.codex/hooks.json', lambda text: without_hooks(text, commands)),
              *((path, without_section) for path in instructions if not shared_instruction_link(path, canonical))]
    changes = []
    for path, clean in edited:
        try:
            before = existing_text(path)
            after = clean(before) if before else before
        except ValueError as error:
            raise ValueError(f'{path}: {error}') from error
        if after != before:
            changes.append(migrate_local.Change(path, before, after, path.stat().st_mode & 0o777))

    removals = [path for path in [home / f'Library/LaunchAgents/{MAINTENANCE_LABEL}.plist'] if path.is_file() and not path.is_symlink()]
    keeps = [path for path in (config, context_root, refresh_root) if path.exists()]
    for name, source, always in (('context-workflow', 'workflow-skill.md', True), ('project-context', 'project-skill.md', False)):
        folder, alias = home / '.claude/skills' / name, skill_alias(home, name)
        skill = folder / 'SKILL.md'
        ours = skill.is_file() and not skill.is_symlink() and (always or skill.read_text() == template(source, home, context_root))
        if ours:
            removals.append(skill)
        elif skill.exists():
            keeps.append(skill)
        if folder.is_dir() and not folder.is_symlink() and all(entry == skill and ours for entry in folder.iterdir()):
            removals.append(folder)
        if alias.path.is_symlink() and os.readlink(alias.path) == alias.target and (ours or not skill.exists()):
            removals.append(alias.path)
    refresh = refresh_root / 'refresh.sh'
    if runs(refresh, runtime / 'refresh_context.py'):
        removals.append(refresh)
    removals.extend(path for path in (home / '.local/bin' / name for name in COMMANDS) if runs(path, runtime / 'agent_context.py'))
    if runtime.parent.is_dir():
        removals.extend(path for path in sorted(runtime.parent.glob(LEFTOVER + '*')) if path.is_dir() and not path.is_symlink())
    if runtime.is_dir() and not runtime.is_symlink():
        removals.append(runtime)
    return Plan(changes=changes, removals=removals, keeps=keeps, notes=notes)


def stop_maintenance(home: Path) -> None:
    if sys.platform == 'darwin' and home == Path.home().resolve() and MAINTENANCE_LABEL in loaded_maintenance(home):
        require_maintenance('bootout', f'gui/{os.getuid()}/{MAINTENANCE_LABEL}')


def remove(path: Path, runtime: Path) -> None:
    if path == runtime:
        # Renamed first, so a deletion that stops partway never blocks a new installation.
        path = runtime.rename(runtime.with_name(LEFTOVER + uuid4().hex[:6]))
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.name.startswith(LEFTOVER):
        shutil.rmtree(path)
    else:
        path.rmdir()


def uninstall(home: Path, *, apply: bool = False) -> Removal:
    home = home.expanduser().resolve()
    plan = build_plan(home)
    if not apply or not (plan.changes or plan.removals):
        return plan.removal(applied=apply)
    with lock(home / '.config/agent-context/install.lock'):
        plan = build_plan(home)
        destination = home / '.config/agent-context/backups' / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid4().hex[:6])
        if plan.changes:
            backup_paths([change.path for change in plan.changes], destination)
            migrate_local.transact(plan.changes)
        # Built before the runtime goes: this process runs from the folder it deletes.
        removal = plan.removal(applied=True, backup_directory=str(destination) if plan.changes else '')
        stop_maintenance(home)
        for path in plan.removals:
            remove(path, home / '.local/share/agent-context')
        return removal


def listed(paths: list[str]) -> list[str]:
    return [f'  {path}' for path in paths]


def report(removal: Removal) -> str:
    if not removal.edits and not removal.removes:
        return 'Glow Up is not installed here. Nothing to remove.'
    kept = ['These stay, with your settings, notes and saved memory:', *listed(removal.keeps)] if removal.keeps else []
    if not removal.applied:
        lines = ['Glow Up would remove:', *listed(removal.removes)] if removal.removes else []
        if removal.edits:
            lines += ['It would take its hooks and instructions out of these files, after a backup:', *listed(removal.edits)]
        return '\n'.join([*lines, *kept, *removal.notes, f'Nothing has changed. To remove Glow Up, run {COMMANDS[0]} uninstall --apply'])
    lines = ['Glow Up is removed. Restart your agent sessions.']
    if removal.removes:
        lines += ['Removed:', *listed(removal.removes)]
    if removal.edits:
        lines += [f'Edited, with backups in {removal.backup_directory}:', *listed(removal.edits)]
    if kept:
        lines += [*kept, 'Delete them yourself if you no longer want them.']
    return '\n'.join([*lines, *removal.notes])
