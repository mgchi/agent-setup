"""Saved Codex trust for registered projects, so Codex starts work there without stopping to ask."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from pydantic import BaseModel

from context_store import Project, atomic_text, linked_path


class TrustEdit(BaseModel):
    text: str
    added: list[Path] = []
    skipped: list[Path] = []

    def notes(self, config: Path) -> list[str]:
        saved = [f'Codex will not stop to ask about trust in {key} (saved in {config}).' for key in self.added]
        manual = [f'Codex trust for {key} was not saved: add trust_level = "trusted" under [projects."{key}"] in {config}.'
                  for key in self.skipped]
        return saved + manual


def trust_keys(projects: list[Project]) -> list[Path]:
    # Codex looks a folder up by itself, then by its main checkout, which also covers worktrees and subfolders.
    keys: list[Path] = []
    for project in projects:
        checkouts = [common.parent for common in project.common_dirs if common.name == '.git']
        for key in (*project.roots, *checkouts):
            if key not in keys:
                keys.append(key)
    return keys


def with_trust(text: str, keys: list[Path]) -> TrustEdit:
    """Add `trusted` for each folder Codex holds no decision on. A saved decision is never changed."""
    added: list[Path] = []
    skipped: list[Path] = []
    for key in keys:
        try:
            document = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            return TrustEdit(text=text, skipped=keys)
        projects = document.get('projects', {})
        entry = projects.get(str(key)) if isinstance(projects, dict) else None
        if isinstance(entry, dict) and 'trust_level' in entry:
            continue
        header = f'[projects.{json.dumps(str(key), ensure_ascii=False)}]\n'
        decision = 'trust_level = "trusted"\n'
        if entry is None:
            gap = ('' if not text or text.endswith('\n') else '\n') + ('\n' if text else '')
            candidate = text + gap + header + decision
        else:
            candidate = text.replace(header, header + decision, 1)
        wanted = {**document, 'projects': {**(projects if isinstance(projects, dict) else {}),
                                           str(key): {**(entry if isinstance(entry, dict) else {}), 'trust_level': 'trusted'}}}
        # An edit is kept only when the file reads back as the old settings plus this one decision.
        try:
            fits = tomllib.loads(candidate) == wanted
        except tomllib.TOMLDecodeError:
            fits = False
        if fits:
            text = candidate
            added.append(key)
        else:
            skipped.append(key)
    return TrustEdit(text=text, added=added, skipped=skipped)


def save_trust(config: Path, projects: list[Project]) -> TrustEdit:
    if linked_path(config):
        raise ValueError('Refusing to edit Codex settings through a symlink.')
    edit = with_trust(config.read_text() if config.exists() else '', trust_keys(projects))
    if edit.added:
        atomic_text(config, edit.text)
    return edit
