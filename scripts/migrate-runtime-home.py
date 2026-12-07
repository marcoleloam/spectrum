#!/usr/bin/env python3
"""Local migration, never run automatically.

The legacy source is HISTORICAL migration input, never a runtime fallback.
No secret values or config contents are included in diagnostics or the journal.
"""
import argparse
import hashlib
import json
import os
import stat
from pathlib import Path
import subprocess
import sys
import tomllib

HOME = Path.home()
OLD = HOME / '.t3' / 'factory'  # Historical source only.
NEW = HOME / '.t3/spectrum'
REPO = Path(__file__).resolve().parents[1]
JOURNAL = HOME / '.t3/spectrum-runtime-migration.json'
PLIST = HOME / 'Library/LaunchAgents/com.spectrum.notify.plist'
LABEL = f'gui/{os.getuid()}/com.spectrum.notify'


def fail(message):
    raise RuntimeError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env['GIT_OPTIONAL_LOCKS'] = '0'
    r = subprocess.run(['git', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null',
                        *args], capture_output=True, text=True, env=env)
    if r.returncode:
        fail('Git inspection failed; details suppressed')
    return r.stdout.strip()


def loaded():
    return subprocess.run(['/bin/launchctl', 'print', LABEL], capture_output=True).returncode == 0


def candidates():
    paths = [PLIST]
    for name in ('.zshrc', '.zprofile', '.zshenv', '.zlogin', '.bashrc', '.bash_profile', '.profile'):
        paths.append(HOME / name)
    paths.extend((HOME / '.config/fish').glob('*.fish'))
    paths.extend((HOME / '.config/fish/conf.d').glob('*.fish'))
    for manifest in sorted((REPO / 'projects').glob('*.toml')):
        repo = Path(tomllib.loads(manifest.read_text())['repo_path']).expanduser()
        common = Path(git('-C', str(repo), 'rev-parse', '--path-format=absolute', '--git-common-dir'))
        paths.append(common / 'config')
    return sorted(set(paths))


def patches(data):
    # Record ONLY path tokens and byte offsets, never surrounding config values.
    result = []
    for before in (str(OLD), '~/.t3/' + 'factory', '$HOME/.t3/' + 'factory', '${HOME}/.t3/' + 'factory'):
        needle = before.encode()
        start = 0
        while (pos := data.find(needle, start)) >= 0:
            result.append([pos, before, before.replace('/factory', '/spectrum')])
            start = pos + len(needle)
    return sorted(result)


def transform(data, edits):
    for pos, before, after in reversed(edits):
        if data[pos:pos + len(before.encode())] != before.encode():
            fail('Path edit no longer matches')
        data = data[:pos] + after.encode() + data[pos + len(before.encode()):]
    return data


EXTERNAL_COMMON = HOME / 'Obsidian/Oraculo/.git'


def resolved(path):
    path = Path(path)
    if not path.is_absolute() or path.resolve(strict=True) != path:
        fail('Unresolved or symlinked Git path')
    return path


def relocated(path, root):
    path = Path(path)
    return root / path.relative_to(OLD) if path.is_relative_to(OLD) else path


def nested_git(root):
    found = []
    for base, dirs, files in os.walk(root, followlinks=False):
        if '.git' in dirs or '.git' in files:
            found.append(str(Path(base).relative_to(root)))
            dirs[:] = [name for name in dirs if name != '.git']
    return sorted(found)


def identity(args):
    head = git(*args, 'rev-parse', '--verify', 'HEAD')
    branch = git(*args, 'rev-parse', '--symbolic-full-name', 'HEAD')
    if git(*args, 'status', '--porcelain=v1', '--untracked-files=all', '--ignore-submodules=none'):
        fail('Dirty Git repository; migration refused')
    # Submodules and alternate object stores need a separate relocation design.
    if any(line.startswith('160000 ') for line in git(*args, 'ls-files', '--stage').splitlines()):
        fail('Submodule dependency is not supported')
    return head, branch


def inspect_common(common):
    resolved(common)
    for base, dirs, files in os.walk(common, followlinks=False):
        for name in dirs + files:
            path = Path(base) / name
            if path.is_symlink() or (path.is_file() and path.stat().st_nlink > 1):
                fail('Git metadata is not self-contained')
        if any(name.endswith('.lock') for name in files):
            fail('Git lock present; stop Git writers first')
    for name in ('objects/info/alternates', 'objects/info/http-alternates', 'commondir'):
        if os.path.lexists(common / name):
            fail('External Git storage dependency refused')
    # Inspect names only. Never retain config values, URLs or credentials.
    names = git('--git-dir=' + str(common), 'config', '--local', '--name-only', '--list').splitlines()
    if any(name.lower().startswith(('include.', 'includeif.', 'core.worktree',
                                    'extensions.worktreeconfig', 'extensions.partialclone'))
           or name.lower().endswith('.promisor') for name in names):
        fail('Git configuration requires unsupported path/storage handling')


def inventory():
    entries = []
    for relative in nested_git(OLD):
        path = resolved(OLD / relative)
        common = resolved(git('-C', str(path), 'rev-parse', '--path-format=absolute', '--git-common-dir'))
        admin = resolved(git('-C', str(path), 'rev-parse', '--absolute-git-dir'))
        if resolved(git('-C', str(path), 'rev-parse', '--show-toplevel')) != path:
            fail('Unexpected Git worktree root')
        kind = 'independent' if admin == common == path / '.git' else 'linked'
        if kind == 'linked' and (admin.parent != common / 'worktrees' or not (path / '.git').is_file()):
            fail('Unsupported linked worktree layout')
        head, branch = identity(['-C', str(path)])
        entries.append(dict(path=str(path), common=str(common), admin=str(admin),
                            kind=kind, head=head, branch=branch))
    commons = {entry['common'] for entry in entries if entry['kind'] == 'independent'}
    commons.add(str(EXTERNAL_COMMON))
    if any(entry['common'] not in commons for entry in entries):
        fail('Common directory outside approved inventory')
    for common in sorted({entry['common'] for entry in entries}):
        inspect_common(Path(common))
    verify_git(entries, OLD, discovery=True)
    return entries


def verify_git(entries, root, discovery=False):
    expected = sorted(str(Path(item['path']).relative_to(OLD)) for item in entries)
    if nested_git(root) != expected:
        fail('Git inventory changed')
    independent = {item['common'] for item in entries if item['kind'] == 'independent'}
    for item in entries:
        if item['common'] not in independent | {str(EXTERNAL_COMMON)}:
            fail('Common directory outside approved inventory')
        path = resolved(relocated(item['path'], root))
        common = resolved(relocated(item['common'], root))
        admin = resolved(relocated(item['admin'], root))
        args = ['--git-dir=' + str(admin), '--work-tree=' + str(path)]
        if identity(args) != (item['head'], item['branch']):
            fail('Git HEAD or branch changed')
        if resolved(git(*args, 'rev-parse', '--path-format=absolute', '--git-common-dir')) != common:
            fail('Git common directory changed')
        if item['kind'] == 'linked':
            if admin.parent != common / 'worktrees':
                fail('Worktree admin directory changed')
            if (admin / 'commondir').read_text().strip() != '../..':
                fail('Unsupported common directory pointer')
            marker = (path / '.git').read_text().strip()
            backlink = (admin / 'gitdir').read_text().strip()
            valid_admin = {str(relocated(item['admin'], side)) for side in (OLD, NEW)}
            valid_marker = {str(relocated(item['path'], side) / '.git') for side in (OLD, NEW)}
            if marker not in {'gitdir: ' + value for value in valid_admin} or backlink not in valid_marker:
                fail('Unexpected worktree registration path')
        if discovery:
            normal = ['-C', str(path)]
            if (resolved(git(*normal, 'rev-parse', '--absolute-git-dir')) != admin
                    or resolved(git(*normal, 'rev-parse', '--show-toplevel')) != path
                    or resolved(git(*normal, 'rev-parse', '--path-format=absolute', '--git-common-dir')) != common
                    or identity(normal) != (item['head'], item['branch'])):
                fail('Worktree discovery verification failed')
            if item['kind'] == 'linked' and (admin / 'gitdir').read_text().strip() != str(path / '.git'):
                fail('Worktree backlink verification failed')
    for value in sorted({item['common'] for item in entries}):
        common = relocated(value, root)
        inspect_common(common)
        for registration in (common / 'worktrees').glob('*'):
            target = Path((registration / 'gitdir').read_text().strip()).parent
            normalized = OLD / target.relative_to(NEW) if target.is_relative_to(NEW) else target
            matches = [item for item in entries if item['path'] == str(normalized)
                       and relocated(item['admin'], root) == registration]
            if (common.is_relative_to(root) or target.is_relative_to(OLD) or target.is_relative_to(NEW)) and len(matches) != 1:
                fail('Uninventoried dependent worktree')


def repair_git(entries, root):
    # Explicit git-dir/work-tree inspection works even while pointers still name the old root.
    verify_git(entries, root)
    for value in sorted({item['common'] for item in entries if item['kind'] == 'linked'}):
        common = relocated(value, root)
        targets = [str(relocated(item['path'], root)) for item in entries
                   if item['kind'] == 'linked' and item['common'] == value]
        git('--git-dir=' + str(common), 'worktree', 'repair', *targets)
    verify_git(entries, root, discovery=True)


def plan():
    if OLD.is_symlink() or NEW.is_symlink() or (OLD.exists() and NEW.exists()):
        fail('Ambiguous runtime destination/source; no merge of directories allowed')
    if not OLD.is_dir() or NEW.exists():
        fail('Expected legacy source and absent destination; resume requires journal')
    if OLD.stat().st_dev != NEW.parent.stat().st_dev:
        fail('Cross-device migration refused; rename must preserve metadata')
    repositories = inventory()
    files = []
    for path in candidates():
        if not path.exists():
            continue
        if path.is_symlink() or path.stat().st_nlink != 1:
            fail('Linked config requires manual review')
        data = path.read_bytes()
        edits = patches(data)
        if edits:
            files.append(dict(path=str(path), before=digest(data), after=digest(transform(data, edits)), edits=edits))
    links = []
    for base in [OLD, HOME / '.local/bin']:
        for directory, dirs, names in os.walk(base, followlinks=False):
            for name in dirs + names:
                path = Path(directory) / name
                if path.is_symlink():
                    target = os.readlink(path)
                    if str(OLD) in target:
                        active = NEW / path.relative_to(OLD) if path.is_relative_to(OLD) else path
                        links.append(dict(path=str(active), before=target, after=target.replace(str(OLD), str(NEW))))
    # Current installation omitted notify's module. Add only this known missing link.
    module = OLD / 'bin/_notify.py'
    if os.path.lexists(module):
        if not module.is_symlink() or module.resolve() != REPO / 'bin/_notify.py':
            fail('Unexpected notify module; review installation')
    else:
        links.append(dict(path=str(NEW / 'bin/_notify.py'), before=None, after=str(REPO / 'bin/_notify.py')))
    readme = OLD / 'README.md'
    if not readme.is_symlink():
        fail('Runtime README must be a symlink')
    links.append(dict(path=str(NEW / 'README.md'), before=os.readlink(readme), after=str(REPO / 'README.md')))
    journal = dict(version=2, repo=str(REPO), files=files, links=links, repositories=repositories, phase='prepared')
    edit_files(journal, check_only=True)
    edit_links(journal, check_only=True, root=OLD)
    return journal


def save(journal):
    # No configuration backups: journal contains hashes, paths and inverse edits only.
    tmp = JOURNAL.with_suffix('.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(journal, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, JOURNAL)


def edit_files(journal, reverse=False, check_only=False):
    for item in journal['files']:
        path = Path(item['path'])
        if path.is_symlink() or path.stat().st_nlink != 1:
            fail('Config linkage changed')
        data = path.read_bytes()
        source, dest = ('after', 'before') if reverse else ('before', 'after')
        if digest(data) == item[dest]:
            continue
        if digest(data) != item[source]:
            fail('Config changed since planning; refusing overwrite')
        edits = item['edits']
        if reverse:
            shift, inverse = 0, []
            for pos, before, after in edits:
                inverse.append([pos + shift, after, before])
                shift += len(after.encode()) - len(before.encode())
            edits = inverse
        output = transform(data, edits)
        if check_only:
            continue
        # Keep the original inode/mode/ACL/xattrs. Journal detects interrupted writes.
        with path.open('r+b') as stream:
            stream.write(output)
            stream.truncate()
            stream.flush()
            os.fsync(stream.fileno())


def edit_links(journal, reverse=False, check_only=False, root=NEW):
    for item in journal['links']:
        path = Path(item['path'])
        if path.is_relative_to(NEW):
            path = root / path.relative_to(NEW)
        before, after = (item['after'], item['before']) if reverse else (item['before'], item['after'])
        current = os.readlink(path) if path.is_symlink() else None
        if current == after and (after is not None or not os.path.lexists(path)):
            continue
        if current != before or (current is None and os.path.lexists(path)):
            fail('Symlink changed since planning')
        if os.path.lexists(path.with_name(path.name + '.migration-link')):
            fail('Temporary symlink already exists')
        if check_only:
            continue
        if after is None:
            path.unlink()
        else:
            temp = path.with_name(path.name + '.migration-link')
            if os.path.lexists(temp):
                fail('Temporary symlink already exists')
            temp.symlink_to(after)
            os.replace(temp, path)


def verify_final(journal, reverse=False):
    root = OLD if reverse else NEW
    expected = 'before' if reverse else 'after'
    verify_git(journal['repositories'], root, discovery=True)
    for item in journal['files']:
        path = Path(item['path'])
        if path.is_symlink() or digest(path.read_bytes()) != item[expected]:
            fail('Final configuration does not match journal')
    for item in journal['links']:
        path = Path(item['path'])
        if path.is_relative_to(NEW):
            path = root / path.relative_to(NEW)
        value = item[expected]
        if value is None:
            if os.path.lexists(path):
                fail('Unexpected final link')
        elif not path.is_symlink() or os.readlink(path) != value:
            fail('Final link does not match journal')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['plan', 'apply', 'rollback'], nargs='?', default='plan')
    parser.add_argument('--marco-approved-merge', action='store_true')
    args = parser.parse_args()
    if args.command == 'plan':
        journal = plan()
        print('Read-only plan: config files:', len(journal['files']), 'symlinks:', len(journal['links']))
        for item in journal['files']:
            print('Path references:', item['path'])
        for item in journal['repositories']:
            print('Git:', item['kind'], item['path'], 'common:', item['common'],
                  'HEAD:', item['head'], 'branch:', item['branch'], 'clean: yes')
        print('Git inventory:', sum(x['kind'] == 'independent' for x in journal['repositories']),
              'independent;', sum(x['kind'] == 'linked' for x in journal['repositories']), 'linked')
        print('No state, configuration, journal or services changed.')
        return
    if not args.marco_approved_merge:
        fail('Requires explicit Marco merge approval; see runbook')
    if REPO != HOME / 'projects/work/spectrum' or git('-C', str(REPO), 'branch', '--show-current') != 'main':
        fail('Execute only from the approved canonical main checkout')
    if git('-C', str(REPO), 'status', '--porcelain'):
        fail('Canonical checkout must be clean')
    if loaded():
        fail('Unload notify and stop other runtime writers before migration')
    if JOURNAL.is_symlink():
        fail('Journal symlink refused')
    if JOURNAL.exists():
        journal = json.loads(JOURNAL.read_text())
        if stat.S_IMODE(JOURNAL.stat().st_mode) != 0o600 or JOURNAL.stat().st_uid != os.getuid():
            fail('Journal must be owned by current user with mode 0600')
        if journal.get('version') != 2 or journal.get('repo') != str(REPO):
            fail('Unexpected migration journal')
    else:
        if args.command == 'rollback':
            fail('No migration journal')
        journal = plan()
        save(journal)
    if args.command == 'apply':
        if journal['phase'] == 'complete':
            if os.path.lexists(OLD) or NEW.is_symlink():
                fail('Ambiguous completed migration state')
            verify_git(journal['repositories'], NEW, discovery=True)
            edit_files(journal, check_only=True)
            edit_links(journal, check_only=True)
            verify_final(journal)
            print('Already migrated; notify remains unloaded')
            return
        if journal['phase'] == 'rolled-back':
            fail('Rolled-back journal retained; review before starting a new migration')
        if OLD.is_dir() and not OLD.is_symlink() and not os.path.lexists(NEW):
            verify_git(journal['repositories'], OLD, discovery=True)
            edit_files(journal, check_only=True)
            edit_links(journal, check_only=True, root=OLD)
            OLD.rename(NEW)
        elif os.path.lexists(OLD) or not NEW.is_dir() or NEW.is_symlink():
            fail('Ambiguous runtime state')
        edit_files(journal, check_only=True)
        edit_links(journal, check_only=True)
        repair_git(journal['repositories'], NEW)
        edit_files(journal)
        edit_links(journal)
        verify_git(journal['repositories'], NEW, discovery=True)
        verify_final(journal)
        journal['phase'] = 'complete'
    else:
        if journal['phase'] == 'rolled-back':
            if os.path.lexists(NEW) or OLD.is_symlink():
                fail('Ambiguous rolled-back migration state')
            verify_git(journal['repositories'], OLD, discovery=True)
            edit_files(journal, reverse=True, check_only=True)
            edit_links(journal, reverse=True, check_only=True, root=OLD)
            verify_final(journal, reverse=True)
            print('Already rolled back')
            return
        if NEW.is_dir() and not NEW.is_symlink() and not os.path.lexists(OLD):
            verify_git(journal['repositories'], NEW)
            edit_files(journal, reverse=True, check_only=True)
            edit_links(journal, reverse=True, check_only=True)
            edit_links(journal, reverse=True)
            edit_files(journal, reverse=True)
            NEW.rename(OLD)
            repair_git(journal['repositories'], OLD)
        elif OLD.is_dir() and not OLD.is_symlink() and not os.path.lexists(NEW):
            repair_git(journal['repositories'], OLD)
            edit_files(journal, reverse=True)
        else:
            fail('Ambiguous rollback state')
        verify_final(journal, reverse=True)
        journal['phase'] = 'rolled-back'
    save(journal)
    print('Migration phase:', journal['phase'], '; notify remains unloaded')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        # Expected errors are static messages, never config values or secret output.
        print(str(error) if isinstance(error, RuntimeError) else 'Migration failed; details suppressed', file=sys.stderr)
        sys.exit(1)
