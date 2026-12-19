import argparse
import hashlib
import json
import os
import re
import stat
import sys

DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FIELDS = ('size', 'mtime_ns', 'sha256')


def identity(s):
    return s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def same(expected, observed, path):
    if identity(expected) != identity(observed):
        raise ValueError(f'changed during scan: {path!r}')


def record(parent, name, info, path):
    handle = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
    try:
        same(info, os.fstat(handle), path)
        with open(f'/proc/self/fd/{handle}', 'rb') as stream:
            same(info, os.fstat(stream.fileno()), path)
            digest = hashlib.sha256()
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
            same(info, os.fstat(stream.fileno()), path)
    finally:
        os.close(handle)
    same(info, os.stat(name, dir_fd=parent, follow_symlinks=False), path)
    return {'path': path, 'kind': 'file', 'size': info.st_size,
            'mtime_ns': info.st_mtime_ns, 'sha256': digest.hexdigest()}


def walk(fd, prefix, device, rows):
    start = os.fstat(fd)
    with os.scandir(fd) as entries:
        names = sorted(entry.name for entry in entries)
    for name in names:
        path = f'{prefix}/{name}' if prefix else name
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISLNK(info.st_mode):
            rows.append({'path': path, 'kind': 'symlink'})
        elif not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            rows.append({'path': path, 'kind': 'special'})
        elif info.st_dev != device:
            raise ValueError(f'cross-device entry: {path!r}')
        elif stat.S_ISREG(info.st_mode):
            rows.append(record(fd, name, info, path))
        else:
            child = os.open(name, DIR, dir_fd=fd)
            try:
                same(info, os.fstat(child), path)
                walk(child, path, device, rows)
                same(info, os.stat(name, dir_fd=fd, follow_symlinks=False), path)
            finally:
                os.close(child)
    same(start, os.fstat(fd), prefix or '.')


def snapshot(root):
    root = os.fspath(root)
    if not root:
        raise ValueError('staging path is empty')
    root = root.rstrip('/') or '/'
    fd = os.open(root, DIR)
    rows = []
    try:
        start = os.fstat(fd)
        walk(fd, '', start.st_dev, rows)
        same(start, os.stat(root, follow_symlinks=False), '.')
    finally:
        os.close(fd)
    return {'version': 1, 'entries': sorted(rows, key=lambda row: row['path'])}


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate JSON key')
    return result


def records(path):
    with open(path, encoding='utf-8') as stream:
        data = json.load(stream, object_pairs_hook=unique)
    if (not isinstance(data, dict) or set(data) != {'version', 'entries'}
            or type(data['version']) is not int or data['version'] != 1
            or not isinstance(data['entries'], list)):
        raise ValueError(f'{path}: expected a version 1 manifest')
    result = {}
    for row in data['entries']:
        if not isinstance(row, dict):
            raise ValueError(f'{path}: invalid record')
        name, kind = row.get('path'), row.get('kind')
        if (not isinstance(name, str) or '\0' in name
                or any(part in ('', '.', '..') for part in name.split('/'))
                or name in result):
            raise ValueError(f'{path}: invalid or duplicate path: {name!r}')
        if kind == 'file':
            if (set(row) != {'path', 'kind', *FIELDS} or type(row['size']) is not int
                    or row['size'] < 0 or type(row['mtime_ns']) is not int
                    or not isinstance(row['sha256'], str)
                    or not re.fullmatch('[0-9a-f]{64}', row['sha256'])):
                raise ValueError(f'{path}: invalid metadata for {name!r}')
        elif kind not in ('symlink', 'special') or set(row) != {'path', 'kind'}:
            raise ValueError(f'{path}: invalid skipped entry for {name!r}')
        result[name] = row
    return result


def diff(left, right):
    before, after = records(left), records(right)
    changes = []
    for path in sorted(before.keys() | after.keys()):
        old, new = before.get(path), after.get(path)
        if old == new:
            continue
        if old is None:
            status, fields = 'added', []
        elif new is None:
            status, fields = 'removed', []
        elif old['kind'] != new['kind']:
            status, fields = 'changed', ['kind']
        else:
            status = 'changed'
            fields = [field for field in FIELDS if old.get(field) != new.get(field)]
        changes.append({'path': path, 'status': status, 'fields': fields})
    return changes


def main():
    parser = argparse.ArgumentParser(description='Compare inventories of a Linux staging tree.')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('snapshot').add_argument('root')
    compare = commands.add_parser('diff')
    compare.add_argument('before')
    compare.add_argument('after')
    args = parser.parse_args()
    try:
        if args.command == 'snapshot':
            result = snapshot(args.root)
            status = 0
        else:
            result = diff(args.before, args.after)
            status = int(bool(result))
    except (OSError, ValueError, RecursionError) as error:
        print(f'treeledger: {error}', file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return status


if __name__ == '__main__':
    raise SystemExit(main())
