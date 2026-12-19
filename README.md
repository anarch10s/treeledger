# treeledger

Compare two inventories of a Linux staging directory. A snapshot records relative paths, byte counts, nanosecond mtimes and SHA-256 digests. Diff identifies the fields that changed, so a same-size replacement and a timestamp-only change stay distinct.

Linux with procfs and Python 3.9+. No packages to install.

```sh
work=$(mktemp -d)
mkdir "$work/stage"
printf 'alpha\n' > "$work/stage/session.txt"
python3 treeledger.py snapshot "$work/stage" > "$work/before.json"
cp -p "$work/stage/session.txt" "$work/reference.txt"
printf 'omega\n' > "$work/stage/session.txt"
touch -r "$work/reference.txt" "$work/stage/session.txt"
python3 treeledger.py snapshot "$work/stage" > "$work/after.json"
python3 treeledger.py diff "$work/before.json" "$work/after.json"
```

```json
[
  {
    "path": "session.txt",
    "status": "changed",
    "fields": [
      "sha256"
    ]
  }
]
```

Exit codes: `0` for a successful snapshot or unchanged diff, `1` for a diff with changes, `2` for an error. Write snapshots outside the staging tree.

Symlinks and special files are listed by kind; their targets or contents are not read. A scan fails if it detects a changed entry or crosses a different device. It cannot provide an atomic view of an active tree. Use a trusted path to a staging copy, preferably read-only: ordinary file reads can change access times where the filesystem allows it. Empty directories and permissions are not inventoried. This is a comparison tool, not disk acquisition or chain-of-custody software. The demo uses synthetic data.

```sh
python3 -B -m unittest -v
```
