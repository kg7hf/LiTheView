# Preparing a publication (L9)

`tools/prepare_publication.py` prepares a publication of this repository to the public LiTheView
repository. It never performs one: it has no code path that pushes, tags, commits or writes to a
remote, and it writes only inside the output folder you give it. A person (or a session after the
owner's OK for that one publication) pushes and tags by hand afterwards.

## What it does

Given a commit of this repository it

1. builds the tree that would be published: the commit's tree minus the files named in
   `tools/publication-deny-list.json` **as it is in that commit** (one reason per entry, a status of
   `proposed` or `confirmed`); a commit without the file is an error. `--deny-list FILE` uses a file
   instead and fails (a finding) unless it equals the commit's copy. The same finding, `DENY-LIST
   DIFFERS`, appears when `tools/publication-deny-list.json` in the checkout (its root is taken from
   git, so a run from `tools/` looks at the same file) is not the commit's copy: edited and not
   committed, deleted, or a different commit checked out. Commit the list, or check out the commit
   being published. In both cases nothing is built: no `tree/` and no `manifest.txt`, only
   `report.txt` with the finding, so the next run needs an empty output folder,
2. writes that tree, a `manifest.txt` and a `report.txt` into the output folder,
3. prints the tree difference against a public commit: files added, removed and changed,
4. checks that `LITHEVIEW_VERSION` in `CMakeLists.txt` is a minor-version bump over the newest
   `v0.x` public tag (`0.<n+1>.0` after `v0.<n>.<m>`); with no `v0.x` tag it only notes the first
   version,
5. lists, for review, the files of the published tree that still contain a configured marker (a
   private name or path),
6. prints the git tree id of the published tree (see "The tree id and the submodule pins").

It fails (exit 1) when a deny-list entry matches nothing (a renamed file would otherwise slip
through), when the version check fails, and with `--require-confirmed` while any entry is still
`proposed`. `--fail-on-markers` turns the marker review into a failure. Exit 2 is a tool, input or
deny-list problem.

## Running it

```
python tools/prepare_publication.py --commit HEAD --output <empty or new folder> ^
    --public-repo <local clone of the public repository> --public-commit <commit>
python tools/prepare_publication.py --commit HEAD --output <empty or new folder> --fetch-public
```

The first form compares with a clone you already have. The second fetches the public repository
(`https://github.com/kg7hf/LiTheView.git`, ref `main`, or `--fetch-public <url> --public-ref <ref>`)
into `<output>/public-scratch`; the fetch is a read, into the output folder. Tag names are read from
the public repository, or given with `--public-tag v0.4.0` (repeatable), which replaces the read.

For a real publication add `--require-confirmed` (and look at every `REVIEW` line).

## What it can run

Every git command goes through one checked runner. It allows `rev-parse`, `ls-tree` and `cat-file`
(reads of this repository and the public one), `tag --list <pattern>` and
`ls-remote --tags` (reading tag names), and, for `--fetch-public` only, an `init` and a `fetch`
whose folder must be inside the output folder. Everything else, including `push`, `tag <name>`,
`commit`, `remote`, `config` and any `--force`, is refused before it starts. The files it writes go
through one function that refuses any path outside the output folder. `tests/scripts/
test_prepare_publication.py` checks the guard, the script's own text, the commands a full run
actually starts, and that the private repository, the public clone and a neighbouring folder are
byte-identical after a run.

## The tree id and the submodule pins

The printed tree id is the id of the published file set **including the 30 submodule pins**
(`examples/*/Middlewares/...`, `Drivers/...`: entries of mode 160000, each a commit id of another
repository). A pin is not a file, so `tree/` does not contain it, and a commit made by copying
`tree/` into a repository would have a different tree id. The pins are carried in `manifest.txt`,
one line per entry: `160000 <commit id> <path>`. To check the id on a real commit, copy `tree/`
into a new repository, add every `160000` line of the manifest with
`git update-index --add --cacheinfo 160000,<commit id>,<path>`, and `git write-tree` prints the
printed id. Without the pins the id differs, by design. Do not run `git add -A` (or `git add .`)
after adding the pins: it finds no file at those paths and removes the pins from the index again,
so `git write-tree` then prints the id without them. Add the files first, the pins last.
The `.gitmodules` file is an ordinary file in `tree/` and
carries the URLs; it is not rewritten (see Limits).

## The deny-list

One entry per withheld file or folder: `path`, `kind` (`file` or `directory`), `reason`, `status`.
Entries start as `proposed`; the owner changes them to `confirmed`. The list itself is withheld from
the published tree (it names private files). Its `markers` section is the list of texts whose
presence in the published tree is reported for review.

## Files that ship and have a rule

Every file under `include/lithe/platform`, `src/platform/headless`, `tests/headless-goldens` and
`tests/designer-fixtures/headless-640x480-smoke` ships in the public tree, and none is on the deny
list. The goldens are text for that reason: a public export screens its files for restricted content
and holds a PNG until a person reviews that file, so no golden is an image, and the designer files, the
generated code and the goldens write a colour as 8 hexadecimal digits and a checksum as 8 or 16
(`HEADLESS_PLATFORM.md`, "Colours and checksums"; `tests/scripts/test_colour_literals.py`).

## Limits

- The deny-list can only remove files. A file that has to change on its way out (for example a
  submodule URL in `.gitmodules` that names the private repository) shows up as a `REVIEW` line and
  as a changed file in the tree difference; it is not rewritten.
- The tree, not the history, is compared: this prepares a tree, not commits.
- Binary files and files over 1 MB are not scanned for markers.
- The deny-list is read from the commit being published, and its digest is printed in the report.
  Any difference between the checked-out list and the commit's list is a finding, committed or not:
  publishing an earlier commit needs that commit checked out.
- A new private file that nobody listed is published: it shows only as one more `A` line in the
  tree difference, with exit 0. Read the added files before you publish.
- With no `v0.x` tag in the public repository, the version rule checks nothing (a first
  publication).
