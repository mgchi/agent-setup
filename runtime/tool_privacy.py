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


# The form of a commit or push whose repository the guard can find. It still checks what is staged there.
GIT_FORM = ' To commit or push, run git alone as one command: git -C <repository> commit -F <message file>.'


def denial(category: str) -> str:
    safe = re.sub(r'[^a-z0-9-]', '-', category.lower())[:64]
    hint = GIT_FORM if safe in {'ambiguous-git-directory', 'ambiguous-git-command'} else ''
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


def path_at(value: str, cwd: Path) -> Path:
    path = Path(value.removeprefix('@')).expanduser()
    return path if path.is_absolute() else cwd / path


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
            target = path_at(arguments.pop(0), target)
        elif option.startswith('-C'):
            target = path_at(option[2:], target)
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


def git_bytes(cwd: Path, args: list[str], *, missing: bool = False, timeout: float = 5) -> bytes:
    with tempfile.TemporaryFile() as output:
        try:
            result = subprocess.run(['git', '-C', str(cwd), *args], stdout=output,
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
            result = subprocess.run(['git', '-C', str(cwd), 'cat-file', '--batch'],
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


def verified_private_repository(index: DisclosureIndex, cwd: Path) -> bool:
    expected = index.private_github_repositories.get(str(cwd.resolve()))
    if not expected:
        return False
    root = git_bytes(cwd, ['rev-parse', '--show-toplevel']).decode().strip()
    remotes = git_bytes(cwd, ['remote']).decode().splitlines()
    urls = git_bytes(cwd, ['remote', 'get-url', '--push', '--all', 'origin']).decode().splitlines()
    allowed = {f'https://github.com/{expected}', f'https://github.com/{expected}.git',
               f'git@github.com:{expected}', f'git@github.com:{expected}.git'}
    if linked(cwd) or Path(root).resolve() != cwd.resolve() or remotes != ['origin'] or not urls or not set(urls) <= allowed:
        raise DisclosureError('private-repository-destination')
    try:
        result = subprocess.run(['gh', 'api', '--hostname', 'github.com', f'repos/{expected}', '--jq', '.private'],
                                capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        raise DisclosureError('private-repository-unverified') from None
    if result.returncode or result.stdout.strip() != 'true':
        raise DisclosureError('private-repository-unverified')
    return True


def staged(index: DisclosureIndex, cwd: Path) -> None:
    private_destination = verified_private_repository(index, cwd)
    scanner = DisclosureIndex(root=index.root) if private_destination else index
    names = git_bytes(cwd, ['diff', '--cached', '--name-only', '--diff-filter=ACMRTUXB', '-z']).split(b'\0')
    baseline: set[tuple[str, str]] | None = None
    for raw_name in names:
        if not raw_name:
            continue
        name = raw_name.decode('utf-8', errors='strict')
        entries = git_bytes(cwd, ['ls-files', '--stage', '-z', '--', name]).split(b'\0')
        for entry in entries:
            if not entry:
                continue
            metadata, _ = entry.split(b'\t', 1)
            mode, oid, stage = metadata.split()
            if mode not in {b'100644', b'100755'} or stage != b'0':
                raise DisclosureError('linked-or-unmerged-staged-file')
            found = scanner.matches(git_bytes(cwd, ['cat-file', 'blob', oid.decode()]))
            if not found:
                continue
            if private_destination:
                raise DisclosureError(sorted(found)[0][0])
            previous = git_bytes(cwd, ['show', f'HEAD:{name}'], missing=True)
            fresh = found - index.matches(previous)
            if fresh:
                if baseline is None:
                    baseline = head_matches(index, cwd)
                fresh -= baseline
            if fresh:
                raise DisclosureError(sorted(fresh)[0][0])


def staged_commands(index: DisclosureIndex, cwd: Path, texts: list[str]) -> None:
    checked: set[Path] = set()
    for text in texts:
        if not re.search(r'\bgit\b[^\n]*\b(?:commit|push)\b', text):
            continue
        if re.search(r'\bcd\b|\$|`|GIT_|--git-dir|--work-tree', text):
            raise DisclosureError('ambiguous-git-directory')
        inspected = False
        for command in re.split(r'[\n;|&]+', text):
            words = shell_words(command)
            for position, word in enumerate(words):
                if word not in GIT:
                    continue
                arguments = words[position + 1:]
                if words[:position] not in ([], ['command']):
                    raise DisclosureError('ambiguous-git-command')
                target = git_directory(arguments, cwd)
                if arguments and arguments[0] in {'commit', 'push'}:
                    inspected = True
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
        if not inspected:
            raise DisclosureError('ambiguous-git-command')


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
        name = tool_name.lower().split('__')[-1].split('.')[-1]
        if name in {'bash', 'exec_command', 'shell_command', 'exec', 'js', 'run_code', 'run'}:
            staged_commands(index, cwd, texts)
        return ''
    except DisclosureError as error:
        return denial(error.category)
    except (OSError, UnicodeError, ValueError, RecursionError):
        return denial('tool-validation')
