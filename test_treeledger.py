import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name('treeledger.py')


class TreeLedgerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / 'stage'
        self.root.mkdir()

    def cli(self, *args):
        return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True,
                              text=True, timeout=5)

    def save(self, name):
        output = self.cli('snapshot', self.root)
        self.assertEqual(output.returncode, 0, output.stderr)
        target = self.base / name
        target.write_text(output.stdout)
        return target

    def test_no_link_or_fifo_read(self):
        (self.root / 'c').write_bytes(b'abc')
        (self.root / 'b').symlink_to(self.base, target_is_directory=True)
        os.mkfifo(self.root / 'a')
        path = self.save('first.json')
        self.assertEqual(path.read_text(), self.save('second.json').read_text())
        rows = json.loads(path.read_text())['entries']
        self.assertEqual([(r['path'], r['kind']) for r in rows],
                         [('a', 'special'), ('b', 'symlink'), ('c', 'file')])
        self.assertEqual(rows[-1]['sha256'],
                         'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')

    def test_diff_content_with_same_size_and_mtime(self):
        current = self.root / 'x'
        current.write_bytes(b'ab')
        (self.root / 'remove').touch()
        before = self.save('before.json')
        stamp = current.stat()
        current.write_bytes(b'cd')
        os.utime(current, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        (self.root / 'add').touch()
        (self.root / 'remove').unlink()
        after = self.save('after.json')
        unchanged = self.cli('diff', before, before)
        self.assertEqual((unchanged.returncode, json.loads(unchanged.stdout)), (0, []))
        result = self.cli('diff', before, after)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            {'path': 'add', 'status': 'added', 'fields': []},
            {'path': 'remove', 'status': 'removed', 'fields': []},
            {'path': 'x', 'status': 'changed', 'fields': ['sha256']},
        ])

    def test_nested_mtime_only(self):
        folder = self.root / 'nested'
        folder.mkdir()
        item = folder / 'sample.txt'
        item.write_text('sample')
        before = self.save('before.json')
        stamp = item.stat()
        os.utime(item, ns=(stamp.st_atime_ns, stamp.st_mtime_ns - 1_000_000_000))
        result = self.cli('diff', before, self.save('after.json'))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)[0]['fields'], ['mtime_ns'])

    def test_root_symlink_rejected(self):
        alias = self.base / 'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        result = self.cli('snapshot', str(alias) + '/')
        self.assertEqual((result.returncode, result.stdout), (2, ''))

    def test_invalid_manifest_rejected(self):
        bad = self.base / 'bad.json'
        bad.write_text('{"version":1,"entries":[{"path":"../outside","kind":"symlink"}]}')
        result = self.cli('diff', bad, bad)
        self.assertEqual((result.returncode, result.stdout), (2, ''))
        self.assertIn('invalid or duplicate path', result.stderr)


if __name__ == '__main__':
    unittest.main()
