"""Best-effort disclosure checks at the supported clients' tool boundary."""

import base64
import binascii
import html
import json
import os
import re
import shlex
import stat
import subprocess
import tempfile
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from urllib.parse import unquote

from pydantic import JsonValue

from disclosure import DisclosureError, DisclosureIndex, RawScanner, linked

MAX_BLOB = 8 * 1024 * 1024
MAX_HEAD_BYTES = 32 * 1024 * 1024
HEAD_SCAN_SECONDS = 4.0
PATHS = re.compile(r"(?:^|[\s\"'=(@])((?:/|~/|\./|\.\./)[^\s\"'<>;|)&]+)")
SHELL_OPERATORS = re.compile(r"[\n\r;|&<>`]|\$[({]")
PATCH_PATH = re.compile(r"^\*\*\* (?:Add|Update|Delete|Move to) File: (.+)$|^\*\*\* Move to: (.+)$", re.MULTILINE)


# The form of a commit or push whose repository the guard can find and that takes only what is staged.
# It still checks what is staged there.
GIT_FORM = ' To commit or push, run git alone as one command: git -C <repository> commit -F <message file>.'


TIME_LIMIT = ' The check ran out of time. Name fewer or smaller files in the call, or commit fewer files at a time.'


def denial(category: str) -> str:
    safe = re.sub(r'[^a-z0-9-]', '-', category.lower())[:64]
    if safe in {'ambiguous-git-directory', 'ambiguous-git-command'} or safe.startswith('unstaged-'):
        hint = GIT_FORM
    elif safe == 'guard-time-limit':
        hint = TIME_LIMIT
    else:
        hint = ''
    return json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse',
        'permissionDecision': 'deny',
        'permissionDecisionReason': f'Local disclosure guard blocked this operation ({safe}).{hint}'}})


# The command's name, then the earlier name that hooks and folders keep.
COMMANDS = ('glow-up', 'agent-context')


def installed_home() -> Path:
    """The home folder this runtime was installed into, which `./install --home` can set apart from the user's own."""
    runtime = Path(__file__).resolve().parent
    if runtime.parts[-3:] == ('.local', 'share', 'agent-context'):
        return runtime.parents[2]
    return Path.home()


def installed_bin() -> Path:
    return installed_home() / '.local/bin'


def installed_cli() -> Path:
    return installed_bin() / COMMANDS[0]


def strings(value: JsonValue) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [text for child in value for text in strings(child)]
    if isinstance(value, dict):
        return [text for key, child in value.items() for text in [key, *strings(child)]]
    return []


def decoded_strings(value: JsonValue) -> list[str]:
    pending = [(text, 0) for text in strings(value)]
    seen: set[str] = set()
    size = 0
    while pending:
        text, depth = pending.pop()
        if text in seen:
            continue
        seen.add(text)
        size += len(text.encode())
        if depth > 8 or size > MAX_BLOB:
            raise DisclosureError('argument-scan-limit')
        variants = [unquote(text), html.unescape(text)]
        variants.append(re.sub(r'\\u([0-9a-fA-F]{4})|\\x([0-9a-fA-F]{2})',
                               lambda match: chr(int(match.group(1) or match.group(2), 16)), text))
        if text.lstrip().startswith(('"', '{', '[')):
            try:
                variants.extend(strings(json.loads(text)))
            except (ValueError, RecursionError):
                pass
        for token in re.findall(r'(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{32,}={0,2}(?![A-Za-z0-9+/])', text):
            try:
                decoded = base64.b64decode(token, validate=True).decode('utf-8')
                if decoded.isprintable() or '\n' in decoded:
                    variants.append(decoded)
            except (ValueError, UnicodeError, binascii.Error):
                pass
        pending.extend((variant, depth + 1) for variant in variants if variant != text and variant not in seen)
    return list(seen)


def beside(value: str, folder: Path) -> Path:
    """The path a name stands for when Git or a shell reads it in `folder`."""
    path = Path(value).expanduser()
    return path if path.is_absolute() else folder / path


def path_at(value: str, cwd: Path) -> Path:
    return beside(value.removeprefix('@'), cwd)


def private(path: Path, index: DisclosureIndex) -> bool:
    if linked(path):
        return False
    resolved = path.resolve()
    return (resolved.is_relative_to(index.root.resolve())
            or resolved in {source.resolve() for source in index.source_files}
            or any(resolved.is_relative_to(root.resolve()) for root in index.private_roots))


def shell_words(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        raise DisclosureError('unparsed-command') from None


def temporary_input(path: Path, index: DisclosureIndex) -> bool:
    """Only disposable run inputs, never canonical context or run receipts."""
    if linked(path):
        return False
    try:
        parts = path.resolve().relative_to(index.root.resolve()).parts
    except ValueError:
        return False
    return (len(parts) == 5 and parts[:2] == ('local', 'runs')
            and re.fullmatch(r'run-[a-f0-9]{24}', parts[2]) is not None
            and parts[3] == 'task-inputs' and path.parent.is_dir()
            and (not path.exists() or stat.S_ISREG(path.stat().st_mode)))


def local_arguments(words: list[str], options: str) -> list[str] | None:
    """A small, nonrecursive option set; no expansion, wrappers or output flags."""
    arguments: list[str] = []
    operands = False
    seen_operand = False
    for word in words:
        if not operands and word == '--':
            operands = True
        elif not operands and word.startswith('-'):
            if seen_operand or len(word) < 2 or any(letter not in options for letter in word[1:]):
                return None
        else:
            if any(character in word for character in '*?[]{}~'):
                return None
            arguments.append(word)
            seen_operand = True
    return arguments or None


def lone_words(command: str) -> list[str]:
    """The words of one command with no pipe, redirect, chain, variable or substitution; empty for anything else."""
    if SHELL_OPERATORS.search(command) or '$' in command:
        return []
    words = shell_words(command)
    # zsh runs `=(command)` and the code in a glob qualifier, so a parenthesis outside quotes is not plain either.
    lexer = shlex.shlex(command, posix=True, punctuation_chars='()')
    lexer.whitespace_split = True
    lexer.commenters = ''
    return words if list(lexer) == words else []


def named_operands(words: list[str]) -> list[str] | None:
    """The files a lone rm, ls, grep, cat, head or tail names, as written; None for any other command."""
    executable = words[0]
    if executable in {'rm', '/bin/rm', '/usr/bin/rm'}:
        arguments = local_arguments(words[1:], 'f')
    elif executable in {'ls', '/bin/ls', '/usr/bin/ls'}:
        arguments = local_arguments(words[1:], 'laAdh1t')
    elif executable in {'grep', '/usr/bin/grep'}:
        # The first operand is the pattern; without a file operand grep would read standard input.
        arguments = local_arguments(words[1:], 'rilnEFwchHovsx')
        arguments = arguments[1:] if arguments and len(arguments) > 1 else None
    elif executable in {'cat', '/bin/cat', 'head', '/usr/bin/head', 'tail', '/usr/bin/tail'}:
        arguments = words[1:]
        if Path(executable).name in {'head', 'tail'} and arguments[:1] == ['-n']:
            if len(arguments) < 3 or not arguments[1].isdigit():
                return None
            arguments = arguments[2:]
        if not arguments or any(word.startswith('-') for word in arguments):
            return None
    else:
        return None
    return arguments


GIT = {'git', '/usr/bin/git', '/opt/homebrew/bin/git'}
GIT_OPTIONS = {'--no-pager', '--paginate', '--no-optional-locks', '--no-replace-objects',
               '--literal-pathspecs', '--glob-pathspecs', '--noglob-pathspecs', '--icase-pathspecs'}


def git_directory(arguments: list[str], cwd: Path) -> Path:
    """Take git's leading options off the arguments and return the directory git will run in."""
    target = cwd
    while arguments and arguments[0].startswith('-'):
        option = arguments.pop(0)
        if option == '-C':
            if not arguments:
                raise DisclosureError('ambiguous-git-directory')
            target = beside(arguments.pop(0), target)
        elif option.startswith('-C'):
            target = beside(option[2:], target)
        elif option not in GIT_OPTIONS:
            raise DisclosureError('ambiguous-git-command')
    return target


def git_named_files(words: list[str], cwd: Path) -> list[Path] | None:
    """The files a lone `git add` or `git diff` names. A commit still checks what is staged."""
    # Git may pass a file to a filter or diff program the repository configures. Naming the file adds nothing
    # to that: `git add -A` and a bare `git diff` reach the same programs and name no file to check.
    if words[0] not in GIT:
        return None
    arguments = words[1:]
    directory = git_directory(arguments, cwd)
    if arguments[:1] == ['add']:
        operands = arguments[1:]
    elif arguments[:1] == ['diff']:
        operands = arguments[2:] if arguments[1:2] in (['--cached'], ['--staged']) else arguments[1:]
    else:
        return None
    files = local_arguments(operands, '')
    return None if files is None else [path_at(word, directory) for word in files]


def private_command(command: str, cwd: Path, index: DisclosureIndex) -> bool:
    words = lone_words(command)
    if not words:
        return False
    executable = words[0]
    if executable in {*COMMANDS, *(str(installed_bin() / name) for name in COMMANDS)} and len(words) > 1:
        offset = 1
        if words[offset] == '--settings' or words[offset].startswith('--settings='):
            if words[offset] == '--settings':
                if len(words) <= offset + 1:
                    return False
                settings = path_at(words[offset + 1], cwd)
                offset += 2
            else:
                settings = path_at(words[offset].split('=', 1)[1], cwd)
                offset += 1
            canonical = installed_home() / '.config/agent-context/settings.json'
            if linked(settings) or settings.resolve() != canonical.resolve():
                return False
        if len(words) <= offset or words[offset] not in {'load', 'status', 'collect', 'checkpoint', 'refresh', 'finish', 'privacy', 'cleanup', 'cooldown', 'forget', 'review', 'begin', 'project', 'adapter', 'adviser', 'config'}:
            return False
        if any(word == '--settings' or word.startswith('--settings=') for word in words[offset + 1:]):
            return False
        file_options = {'--file', '--local-file', '--answer-file', '--request-file', '--prompt-file', '--evidence'}
        for offset, word in enumerate(words):
            if word in file_options and (offset + 1 >= len(words) or not private(path_at(words[offset + 1], cwd), index)):
                return False
            if any(word.startswith(option + '=') for option in file_options):
                if not private(path_at(word.split('=', 1)[1], cwd), index):
                    return False
        return True
    operands = named_operands(words)
    if operands is None:
        return False
    # Removal is for a run's own input files only; canonical context stays.
    allowed = temporary_input if Path(executable).name == 'rm' else private
    return all(allowed(path_at(word, cwd), index) for word in operands)


def local_file_target(cwd: Path, tool: str, payload: JsonValue, *, changing: bool = False) -> Path | None:
    """The file a plain read, write or edit call names; None when the call carries anything else."""
    if not isinstance(payload, dict):
        return None
    name = tool.lower().split('__')[-1].split('.')[-1]
    allowed = {'file_path', 'path', 'offset', 'limit'}
    if name in {'write', 'write_file'}:
        allowed = {'file_path', 'path', 'content'}
    elif name in {'edit', 'edit_file'}:
        allowed = {'file_path', 'path', 'old_string', 'new_string', 'old_str', 'new_str', 'replace_all'}
    elif changing or name not in {'read', 'read_file'}:
        return None
    target = payload.get('file_path', payload.get('path'))
    if not set(payload) <= allowed or {'file_path', 'path'} <= set(payload) or not isinstance(target, str):
        return None
    return path_at(target, cwd)


def private_operation(index: DisclosureIndex, cwd: Path, tool: str, payload: JsonValue) -> bool:
    if not isinstance(payload, dict):
        return False
    name = tool.lower().split('__')[-1].split('.')[-1]
    if name in {'read', 'read_file', 'write', 'write_file', 'edit', 'edit_file'}:
        target = local_file_target(cwd, tool, payload)
        return target is not None and private(target, index)
    command = payload.get('command', payload.get('cmd'))
    if name in {'bash', 'exec_command', 'shell_command'} and isinstance(command, str):
        return private_command(command, cwd, index)
    patch = payload.get('patch', payload.get('input', command))
    if name == 'apply_patch' and isinstance(patch, str):
        targets = [first or second for first, second in PATCH_PATH.findall(patch)]
        if '*** Delete File:' in patch:
            # Deletion is local cleanup and attaches nothing. Mixed patches and
            # deletion outside the dedicated scratch directory stay guarded.
            return (len(payload) == 1 and bool(targets)
                    and re.fullmatch(r'\*\*\* Begin Patch\n(?:\*\*\* Delete File: [^\n]+\n)+\*\*\* End Patch\n?', patch) is not None
                    and all(temporary_input(path_at(value, cwd), index) for value in targets))
        return bool(targets) and '*** Delete File:' not in patch and all(private(path_at(value, cwd), index) for value in targets)
    return False


def local_files(cwd: Path, tool: str, payload: JsonValue) -> set[Path]:
    """The files a plain local call names. Such a call sends nothing, so they are not matched against private text."""
    if not isinstance(payload, dict):
        return set()
    name = tool.lower().split('__')[-1].split('.')[-1]
    command = payload.get('command', payload.get('cmd'))
    patch = payload.get('patch', payload.get('input', command))
    files: list[Path] | None = None
    try:
        if name in {'read', 'read_file', 'write', 'write_file', 'edit', 'edit_file'}:
            target = local_file_target(cwd, tool, payload)
            files = None if target is None else [target]
        elif name in {'bash', 'exec_command', 'shell_command'} and isinstance(command, str):
            words = lone_words(command)
            operands = named_operands(words) if words else None
            if operands is not None:
                files = [path_at(word, cwd) for word in operands]
            elif words:
                files = git_named_files(words, cwd)
        elif name == 'apply_patch' and isinstance(patch, str) and len(payload) == 1:
            targets = [first or second for first, second in PATCH_PATH.findall(patch)]
            written = re.findall(r'^\*\*\* (?:Add|Update) File: (.+)$', patch, re.MULTILINE)
            # A deletion or a move is not a plain edit, so a patch that holds one keeps the full check.
            files = [path_at(value, cwd) for value in written] if written == targets else None
    except (DisclosureError, RuntimeError):
        # A git option the guard cannot read, or a home folder that does not exist: the call names no file here.
        return set()
    return set(files or [])


def executable_reference(cwd: Path, tool: str, payload: JsonValue) -> Path | None:
    """Identify only an explicit executable in a single, unexpanded command."""
    if not isinstance(payload, dict) or tool.lower().split('__')[-1].split('.')[-1] not in {'bash', 'exec_command', 'shell_command'}:
        return None
    command = payload.get('command', payload.get('cmd'))
    if not isinstance(command, str) or SHELL_OPERATORS.search(command) or '$' in command:
        return None
    words = shell_words(command)
    if not words or '/' not in words[0]:
        return None
    path = path_at(words[0], cwd)
    return path if path.is_file() and path.stat().st_mode & 0o111 else None


def references(texts: list[str], cwd: Path, index: DisclosureIndex | None = None) -> set[Path]:
    paths: set[Path] = set()
    for text in texts:
        candidates = [match.group(1).rstrip(',') for match in PATHS.finditer(text)]
        candidates.extend(first or second for first, second in PATCH_PATH.findall(text))
        # Whole string values preserve spaces in structured attachment paths.
        if len(text) < 4096 and '\n' not in text:
            candidates.append(text)
        try:
            lexer = shlex.shlex(text, posix=True, punctuation_chars=';&|<>()')
            lexer.whitespace_split = True
            lexer.commenters = ''
            words = list(lexer)
        except ValueError:
            words = []
        candidates.extend(word for word in words if not word.startswith('-'))
        for offset, word in enumerate(words):
            if word in {'--body-file', '--file', '--input', '--data-binary', '--data', '-d', '-F', '--form', '--upload-file', '-T', '--attach'}:
                if offset + 1 < len(words):
                    candidates.append(words[offset + 1].split('=@', 1)[-1])
            elif word.startswith('@') or '=@' in word:
                candidates.append(word.split('=@', 1)[-1])
            elif re.match(r'--(?:body-file|file|input|upload-file|attach)=', word):
                candidates.append(word.split('=', 1)[1])
        for candidate in candidates:
            if not candidate or '\x00' in candidate or '://' in candidate or len(candidate) > 4096:
                continue
            try:
                path = path_at(candidate, cwd)
                # A private glob or not-yet-created file is still a private
                # reference; existence must not turn a denied command public.
                if path.exists() or path.is_symlink() or (index is not None and private(path, index)):
                    paths.add(path)
            except (OSError, RuntimeError, ValueError):
                continue
    return paths


# `git replace` makes Git show one object in place of another. A commit and a push take the object itself,
# so every read asks for it as it is stored.
GIT_READ = ['git', '--no-replace-objects']


def git_bytes(cwd: Path, args: list[str], *, missing: bool = False, timeout: float = 5) -> bytes:
    with tempfile.TemporaryFile() as output:
        try:
            result = subprocess.run([*GIT_READ, '-C', str(cwd), *args], stdout=output,
                                    stderr=subprocess.DEVNULL, timeout=timeout, check=False)
            if result.returncode:
                if missing:
                    return b''
                raise DisclosureError('git-scan-failed')
            output.seek(0)
            data = output.read(MAX_BLOB + 1)
            if len(data) > MAX_BLOB:
                raise DisclosureError('git-scan-limit')
            return data
        except (OSError, subprocess.SubprocessError):
            raise DisclosureError('git-scan-failed') from None


def head_matches(index: DisclosureIndex, cwd: Path) -> set[tuple[str, str]]:
    deadline = time.monotonic() + HEAD_SCAN_SECONDS
    matches: set[tuple[str, str]] = set()
    entries = git_bytes(cwd, ['ls-tree', '-r', '-l', '-z', 'HEAD'], missing=True,
                        timeout=HEAD_SCAN_SECONDS).split(b'\0')
    blobs: dict[bytes, int] = {}
    total = 0
    for entry in entries:
        if not entry:
            continue
        metadata, _ = entry.split(b'\t', 1)
        mode, kind, oid, raw_size = metadata.split()
        if kind != b'blob' or mode not in {b'100644', b'100755'}:
            continue
        size = int(raw_size)
        if size < 0 or size > MAX_BLOB or not re.fullmatch(rb'[0-9a-f]{40}|[0-9a-f]{64}', oid):
            raise DisclosureError('git-scan-limit')
        if oid not in blobs:
            total += size
            blobs[oid] = size
        if total > MAX_HEAD_BYTES or len(blobs) > 20000:
            raise DisclosureError('git-scan-limit')
    if not blobs:
        return matches
    with tempfile.TemporaryFile() as output:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise DisclosureError('git-scan-time-limit')
        try:
            result = subprocess.run([*GIT_READ, '-C', str(cwd), 'cat-file', '--batch'],
                                    input=b'\n'.join(blobs) + b'\n', stdout=output,
                                    stderr=subprocess.DEVNULL, timeout=remaining, check=False)
        except (OSError, subprocess.SubprocessError):
            raise DisclosureError('git-scan-failed') from None
        if result.returncode or output.tell() > total + len(blobs) * 128:
            raise DisclosureError('git-scan-failed')
        output.seek(0)
        for oid, size in blobs.items():
            header = output.readline(128).split()
            if header != [oid, b'blob', str(size).encode()]:
                raise DisclosureError('git-scan-incomplete')
            scanner = RawScanner(index, matching=True)
            unread = size
            while unread:
                if time.monotonic() >= deadline:
                    raise DisclosureError('git-scan-time-limit')
                chunk = output.read(min(unread, 65536))
                if not chunk:
                    raise DisclosureError('git-scan-incomplete')
                scanner.feed(chunk)
                unread -= len(chunk)
            scanner.feed(b'', final=True)
            matches.update(scanner.matches)
            if output.read(1) != b'\n':
                raise DisclosureError('git-scan-incomplete')
        if output.read(1) or time.monotonic() >= deadline:
            raise DisclosureError('git-scan-incomplete')
    return matches


def git_store(cwd: Path) -> Path | None:
    """The folder that holds the repository `cwd` is in, which every working tree of that repository shares."""
    found = git_bytes(cwd, ['rev-parse', '--git-common-dir'], missing=True).decode().rstrip('\n')
    return cwd / found if found else None


def registered_private(index: DisclosureIndex, cwd: Path) -> tuple[str, str] | None:
    """The registered private repository `cwd` is in, as its folder and its GitHub name."""
    if not index.private_github_repositories:
        return None
    store = git_store(cwd)
    for folder, name in index.private_github_repositories.items():
        registered = git_store(Path(folder))
        try:
            # Compared as files on disk: another spelling of the path, the `.git` folder and a second working
            # tree all reach the same repository.
            if store and registered and store.samefile(registered):
                return folder, name
        except OSError:
            continue
    return None


def verified_private_repository(index: DisclosureIndex, cwd: Path) -> bool:
    registered = registered_private(index, cwd)
    if not registered:
        return False
    folder, expected = registered
    here = str(cwd.resolve())
    top = git_bytes(cwd, ['rev-parse', '--show-toplevel'], missing=True).decode().rstrip('\n')
    remotes = git_bytes(cwd, ['remote']).decode().splitlines()
    urls = git_bytes(cwd, ['remote', 'get-url', '--push', '--all', 'origin']).decode().splitlines()
    allowed = {f'https://github.com/{expected}', f'https://github.com/{expected}.git',
               f'git@github.com:{expected}', f'git@github.com:{expected}.git'}
    # Only the registered folder's own root, under its own name. Every other way into the repository is refused.
    if (linked(cwd) or here != folder or top != here
            or remotes != ['origin'] or not urls or not set(urls) <= allowed):
        raise DisclosureError('private-repository-destination')
    try:
        result = subprocess.run(['gh', 'api', '--hostname', 'github.com', f'repos/{expected}', '--jq', '.private'],
                                capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        raise DisclosureError('private-repository-unverified') from None
    if result.returncode or result.stdout.strip() != 'true':
        raise DisclosureError('private-repository-unverified')
    return True


def repository_root(cwd: Path) -> Path:
    """Git prints names from the top of the repository, so a scan has to run there."""
    top = git_bytes(cwd, ['rev-parse', '--show-toplevel'], missing=True).decode().rstrip('\n')
    if not top:
        return cwd
    # `core.worktree` can put the top outside the repository, where a scan would read another one or none.
    store = ['rev-parse', '--absolute-git-dir']
    if git_bytes(Path(top), store, missing=True) != git_bytes(cwd, store, missing=True):
        raise DisclosureError('ambiguous-git-directory')
    return Path(top)


def staged_blobs(root: Path) -> Iterator[tuple[str, bytes]]:
    """Each staged file's name and text. One listing and one read, however many files are staged."""
    listing = git_bytes(root, ['diff', '--cached', '--raw', '--no-abbrev', '--no-renames',
                               '--diff-filter=ACMRTUXB', '-z']).split(b'\0')
    files: list[tuple[str, bytes]] = []
    for metadata, raw_name in zip(listing[::2], listing[1::2]):
        _, mode, _, oid, _ = metadata.split()
        # A link, a submodule and a file still in conflict have another mode.
        if mode not in {b'100644', b'100755'}:
            raise DisclosureError('linked-or-unmerged-staged-file')
        files.append((raw_name.decode('utf-8', errors='strict'), oid))
    if not files:
        return
    with tempfile.TemporaryFile() as wanted:
        wanted.write(b''.join(oid + b'\n' for _, oid in files))
        wanted.seek(0)
        try:
            reader = subprocess.Popen([*GIT_READ, '-C', str(root), 'cat-file', '--batch'], stdin=wanted,
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            raise DisclosureError('git-scan-failed') from None
        with reader:
            try:
                for name, oid in files:
                    # Git answers `missing` for a file it cannot find, and nothing once it has ended.
                    header = re.fullmatch(re.escape(oid) + rb' blob (\d+)\n', reader.stdout.readline(128))
                    if not header:
                        raise DisclosureError('git-scan-incomplete')
                    size = int(header[1])
                    if size > MAX_BLOB:
                        raise DisclosureError('git-scan-limit')
                    content = reader.stdout.read(size)
                    # The line break after a file is missing when Git ended before it handed the whole file over.
                    if reader.stdout.read(1) != b'\n':
                        raise DisclosureError('git-scan-incomplete')
                    yield name, content
            finally:
                reader.kill()


def files_on_disk(root: Path, *, untracked: bool) -> Iterator[tuple[str, bytes]]:
    """Tracked files changed on disk and, with `untracked`, the new files a `git add` would take."""
    # `dirty` keeps Git from walking each submodule's files. It still lists a submodule that moved to another
    # commit, and a plain file that now stands where one was.
    listings = [['--no-optional-locks', 'diff-files', '--name-only', '--diff-filter=ACMRTUXB',
                 '--ignore-submodules=dirty', '-z']]
    if untracked:
        listings.append(['ls-files', '--others', '--exclude-standard', '-z'])
    deadline = time.monotonic() + HEAD_SCAN_SECONDS
    total = 0
    for listing in listings:
        for raw_name in git_bytes(root, listing).split(b'\0'):
            if not raw_name:
                continue
            name = raw_name.decode('utf-8', errors='strict')
            path = root / name
            try:
                mode = path.lstat().st_mode
                # Git records only the commit a submodule or nested repository is on, so a folder is not read.
                if stat.S_ISDIR(mode):
                    continue
                # A link refuses here as it does once it is staged.
                if not stat.S_ISREG(mode):
                    raise DisclosureError('linked-file')
                with path.open('rb') as source:
                    content = source.read(MAX_BLOB + 1)
            except OSError:
                raise DisclosureError('git-scan-failed') from None
            total += len(content)
            if len(content) > MAX_BLOB or total > MAX_HEAD_BYTES:
                raise DisclosureError('git-scan-limit')
            if time.monotonic() >= deadline:
                raise DisclosureError('git-scan-time-limit')
            yield name, content


def refuse_fresh(index: DisclosureIndex, cwd: Path, root: Path, contents: Iterable[tuple[str, bytes]]) -> None:
    """Refuse private text a commit run in `cwd` would add. Text the last commit already holds is not new."""
    private_destination = verified_private_repository(index, cwd)
    scanner = DisclosureIndex(root=index.root) if private_destination else index
    baseline: set[tuple[str, str]] | None = None
    for name, content in contents:
        found = scanner.matches(content)
        if not found:
            continue
        if private_destination:
            raise DisclosureError(sorted(found)[0][0])
        previous = git_bytes(root, ['show', f'HEAD:{name}'], missing=True)
        fresh = found - index.matches(previous)
        if fresh:
            if baseline is None:
                baseline = head_matches(index, root)
            fresh -= baseline
        if fresh:
            raise DisclosureError(sorted(fresh)[0][0])


def staged(index: DisclosureIndex, cwd: Path) -> None:
    root = repository_root(cwd)
    refuse_fresh(index, cwd, root, staged_blobs(root))


def unstaged(index: DisclosureIndex, cwd: Path, *, untracked: bool) -> None:
    """Check files as they are on disk, for a commit that takes more than what is staged."""
    root = repository_root(cwd)
    try:
        refuse_fresh(index, cwd, root, files_on_disk(root, untracked=untracked))
    except DisclosureError as error:
        # The category tells `denial` to name the form that takes only what is staged.
        raise DisclosureError(f'unstaged-{error.category}') from None


# `git commit` words that put no file in the commit: flags, and options that take the next word as their value.
COMMIT_FLAGS = {'--amend', '--no-edit', '-e', '--edit', '-q', '--quiet', '-v', '--verbose', '-s', '--signoff',
                '--no-signoff', '-n', '--no-verify', '--verify', '--allow-empty', '--allow-empty-message',
                '--reset-author', '--dry-run', '--status', '--no-status', '-S', '--gpg-sign', '--no-gpg-sign'}
COMMIT_VALUES = {'-m', '--message', '-F', '--file', '-C', '--reuse-message', '-c', '--reedit-message', '--fixup',
                 '--squash', '--author', '--date', '--cleanup', '--trailer', '-t', '--template'}


# The rest of a word that starts with `-S` names a key, so `-S` is no part of a run of short flags.
SHORT_FLAGS = ''.join(flag[1] for flag in COMMIT_FLAGS - {'-S'} if len(flag) == 2)


def index_only(arguments: list[str]) -> bool:
    """Whether a `git commit` takes only what is staged. A word this does not know may name or stage a file."""
    words = iter(arguments)
    for word in words:
        option, equals, _ = word.partition('=')
        if len(word) > 2 and word[0] == '-' and word[1] != '-':
            # Short flags written as one word. The last may take the rest of the word, or the next word, as its value.
            rest = word[1:].lstrip(SHORT_FLAGS)
            if rest and '-' + rest[0] not in COMMIT_VALUES:
                return False
            if len(rest) == 1:
                next(words, None)
        elif word in COMMIT_VALUES:
            next(words, None)
        elif word not in COMMIT_FLAGS and not (equals and option.startswith('--')
                                               and option in COMMIT_VALUES | {'--gpg-sign'}):
            return False
    return True


MESSAGE_FILE = re.compile(r'--file?(?:=(?P<long>.*))?|-(?!-)[A-Za-z]*?F(?P<short>.*)', re.DOTALL)


def message_files(arguments: list[str]) -> Iterator[str]:
    """The files a `git commit` reads its message from, as the call names them."""
    words = iter(arguments)
    for word in words:
        named = MESSAGE_FILE.fullmatch(word)
        if named:
            yield named['long'] or named['short'] or next(words, '')


# Going on after a stop, each of these commits what is staged.
STOPPED = {'merge', 'rebase', 'cherry-pick', 'revert', 'am'}
# Git takes a long option cut short while no other starts the same way, so `--con` is the least of `--continue`.
CUT_SHORT = '(?:t(?:i(?:n(?:ue?)?)?)?)?'
GOES_ON = re.compile(rf'--con{CUT_SHORT}|--resolved')


def finishes(arguments: list[str]) -> bool:
    return arguments[:1] != [] and arguments[0] in STOPPED and any(GOES_ON.fullmatch(word) for word in arguments[1:])


def forced_add(arguments: list[str]) -> bool:
    """Whether a `git add` takes files Git ignores, which the files-on-disk listing leaves out."""
    if arguments[:1] not in (['add'], ['stage']):
        return False
    options = arguments[1:arguments.index('--')] if '--' in arguments else arguments[1:]
    return any(re.fullmatch(r'-[A-Za-z]*f[A-Za-z]*|--f(?:o(?:r(?:ce?)?)?)?', word) is not None for word in options)


# What a shell drops from inside a word: quotes, backslashes, and the `$` or backquotes of a part that comes to
# nothing. A NUL stands where a line ends in a backslash: a shell joins the two lines there, except in a comment.
INSIDE = r'''[\0\\'"$`]*'''


def holding(word: str) -> str:
    return INSIDE.join(word)


GIT_WORD = re.compile(rf"\b{holding('git')}\b")
COMMIT_OR_PUSH = re.compile(rf"\b(?:{holding('commit')}|{holding('push')})\b")
SEND_WORD = re.compile(rf"{COMMIT_OR_PUSH.pattern}"
                       rf"|(?<![\w-])(?:{holding('--con')}{CUT_SHORT}|{holding('--resolved')})(?![\w-])")
OTHER_FOLDER = re.compile(rf"\b(?:{holding('cd')}|{holding('chdir')}|{holding('pushd')}|{holding('popd')})\b"
                          rf"|\$|`|{holding('GIT_')}|--git-dir|--work-tree")
GROUPED = re.compile(r'[({]+')
# `&>` and `>&` send output elsewhere, so the words after them belong to the same command.
BETWEEN_COMMANDS = re.compile(r'(?:[\n;|]|(?<![<>])&(?!>))+')
# In quotes or against a word, a `&` beside `<` or `>` may not be the redirect it looks like.
# So a text that holds one is read a second time with every `&` ending a command.
EVERY_AMPERSAND = re.compile(r'[\n;|&]+')
REDIRECT_AMPERSAND = re.compile(r'[<>]&|&>')
# Output sent to the null device or to another output of the same command, written last. It stages nothing.
SILENCED = re.compile(r'(?:\s+(?:[012]?(?:>>?|<)\s?/dev/null|&>>?\s?/dev/null|[12]?>&[12]))+\s*$')


def names_a_send(text: str, word: re.Pattern[str] = SEND_WORD) -> bool:
    """Whether a line of the text holds the word git and, after it, commit, push or an option that goes on after a stop."""
    # Two searches for each line. One pattern for both starts over at every `git` on a long line.
    for line in text.split('\n'):
        found = GIT_WORD.search(line)
        if found and word.search(line, found.end()):
            return True
    return False


def holds_a_send(text: str) -> bool:
    """Whether the text holds a commit or a push, with a line that ends in a backslash read as one with the next."""
    return names_a_send(text.replace('\\\n', '\0'))


def git_commands(words: list[str], cwd: Path) -> Iterator[tuple[Path, list[str]]]:
    """Each run of git among a command's words: the folder it runs in, and its words after git's own options."""
    for position, word in enumerate(words):
        if word in GIT:
            if words[:position] not in ([], ['command']):
                raise DisclosureError('ambiguous-git-command')
            arguments = words[position + 1:]
            yield git_directory(arguments, cwd), arguments


def refuse_unread_at_every_ampersand(text: str, cwd: Path) -> None:
    """Refuse a text that holds no commit or push the guard reads when every `&` ends a command."""
    read = False
    for command in EVERY_AMPERSAND.split(text):
        for _, arguments in git_commands(shell_words(command), cwd):
            read = read or arguments[:1] in (['commit'], ['push'])
    if not read:
        raise DisclosureError('ambiguous-git-command')


def staged_commands(index: DisclosureIndex, cwd: Path, texts: list[str]) -> None:
    checked: set[Path] = set()
    on_disk: set[tuple[Path, bool]] = set()
    for text in texts:
        if not holds_a_send(text):
            continue
        if '\\\n' in text:
            raise DisclosureError('ambiguous-git-command')
        if OTHER_FOLDER.search(text):
            raise DisclosureError('ambiguous-git-directory')
        # zsh runs the commands inside `=( )`, `<( )` and `>( )` before the command that names them.
        if re.search(r'[<>=]\(', text):
            raise DisclosureError('ambiguous-git-command')
        inspected = sent = False
        # A command that runs before a commit in the same call can stage files this check has not seen.
        earlier = forced = False
        for command in BETWEEN_COMMANDS.split(text):
            words = shell_words(SILENCED.sub('', command))
            gated = False
            for target, arguments in git_commands(words, cwd):
                forced = forced or forced_add(arguments)
                finishing = finishes(arguments)
                if arguments and (arguments[0] in {'commit', 'push'} or finishing):
                    inspected = gated = True
                    sent = sent or not finishing
                    if arguments[0] != 'push' and forced:
                        raise DisclosureError('ambiguous-git-command')
                    if arguments[0] == 'commit':
                        for name in message_files(arguments[1:]):
                            # Git reads the file in the folder it runs in, which `-C` sets apart from the call's own.
                            path = beside(name, target)
                            if name not in ('', '-') and path.exists():
                                index.scan_file(path)
                    if arguments[0] == 'push' and str(target.resolve()) in index.private_github_repositories:
                        positional = []
                        for argument in arguments[1:]:
                            if argument.startswith('-'):
                                if argument not in {'-u', '--set-upstream', '--dry-run'}:
                                    raise DisclosureError('private-repository-push-arguments')
                            else:
                                positional.append(argument)
                        if positional and (positional[0] != 'origin' or any(
                                not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_./:+-]*', ref) or '://' in ref
                                for ref in positional[1:])):
                            raise DisclosureError('private-repository-push-arguments')
                    if target not in checked:
                        staged(index, target)
                        checked.add(target)
                    takes_more = arguments[0] != 'push' and (
                        earlier or not (finishing or index_only(arguments[1:])))
                    if takes_more and (target, earlier) not in on_disk:
                        unstaged(index, target, untracked=earlier)
                        on_disk.add((target, earlier))
            # `(git commit` runs git, and so does `{git commit` in zsh. The loop above read each as some other word.
            if names_a_send(command) and any(GROUPED.sub('', word, count=1) in GIT for word in words if GROUPED.match(word)):
                raise DisclosureError('ambiguous-git-command')
            earlier = earlier or (bool(words) and not gated)
        # A step that goes on after a stop does not account for the word commit or push somewhere else in the text.
        if not inspected or (not sent and names_a_send(text, COMMIT_OR_PUSH)):
            raise DisclosureError('ambiguous-git-command')
        # A commit read whole across the `&` of a redirect must not vouch for one the shell runs and the guard cannot read.
        if REDIRECT_AMPERSAND.search(text) and names_a_send(text, COMMIT_OR_PUSH):
            refuse_unread_at_every_ampersand(text, cwd)


def as_one_line(payload: JsonValue) -> list[str]:
    """A command given as a list of words, written as the one line it runs as."""
    command = payload.get('command', payload.get('cmd')) if isinstance(payload, dict) else None
    if not isinstance(command, list):
        return []
    # A word that holds a commit of its own is a script or a message, read as its own text. Only its place is kept.
    return [shlex.join('x' if names_a_send(word) else word for word in command if isinstance(word, str))]


SHELL_TOOLS = {'bash', 'exec_command', 'shell_command', 'exec', 'js', 'run_code', 'run', 'monitor', 'shell', 'local_shell'}


def commit_texts(tool_name: str, tool_input: JsonValue, texts: list[str]) -> list[str]:
    """What the commit check reads: every text of a shell tool's call, and a list of words as its one line."""
    if tool_name.lower().split('__')[-1].split('.')[-1] not in SHELL_TOOLS:
        return []
    return texts + as_one_line(tool_input)


def sends(tool_name: str, tool_input: JsonValue) -> bool:
    """Whether the commit check reads the call. A call whose text cannot be read counts: the guard refuses it."""
    try:
        return any(holds_a_send(text) for text in commit_texts(tool_name, tool_input, decoded_strings(tool_input)))
    except (DisclosureError, OSError, UnicodeError, ValueError, RecursionError):
        return True


def guard(index: DisclosureIndex, cwd: Path, tool_name: str, tool_input: JsonValue) -> str:
    try:
        if isinstance(tool_input, dict) and isinstance(tool_input.get('workdir'), str):
            cwd = path_at(tool_input['workdir'], cwd)
        texts = decoded_strings(tool_input)
        credentials = DisclosureIndex(root=index.root)
        if private_operation(index, cwd, tool_name, tool_input):
            for text in texts:
                credentials.scan(text)
            return ''
        for text in texts:
            index.scan(text)
        executable = executable_reference(cwd, tool_name, tool_input)
        edited = local_file_target(cwd, tool_name, tool_input, changing=True)
        local = local_files(cwd, tool_name, tool_input)
        for path in references(texts, cwd, index):
            # Interpreter and package-manager launchers are commonly symlinked.
            # Resolve and scan this one executable; attachment arguments stay as written.
            if path == executable and linked(path):
                path = path.resolve(strict=True)
            if private(path, index):
                raise DisclosureError('private-path-egress')
            # A write or edit sends only its own text, so a file that text names is not attached.
            if edited is not None and path != edited:
                continue
            if path.is_dir() and not linked(path):
                continue
            # The platform's exact null device cannot contain an attachment.
            # Do not follow aliases or exempt other devices, FIFOs or sockets.
            if path == Path(os.devnull) and not linked(path) and stat.S_ISCHR(path.stat().st_mode):
                continue
            # The text of the call is checked in full above. A file it only opens here keeps the credential and link checks.
            (credentials if path in local else index).scan_file(path)
        staged_commands(index, cwd, commit_texts(tool_name, tool_input, texts))
        return ''
    except DisclosureError as error:
        return denial(error.category)
    except (OSError, UnicodeError, ValueError, RecursionError):
        return denial('tool-validation')
