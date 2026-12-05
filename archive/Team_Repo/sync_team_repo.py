#!/usr/bin/env python3
"""Copy pinned team snapshots into archive/Team_Repo/ and verify them.

The team repository keeps its designs on branches that are not merged with each other,
so every branch is copied here as its own folder. Files are written the way a Git
checkout of the team clone writes them: its `* text=auto` rule gives text files the
platform's line endings, which the team scripts rely on. manifest.json records the
commit and the Git blob id of every file, so the copies can be checked at any time;
the check compares content with line endings normalized. Snapshot and manifest
paths are resolved beside this script, independently of the working directory.
Run these examples from the project root; an explicit --team-repo path is
resolved against the invocation working directory, not this archive directory.

    # import every snapshot folder that does not exist yet, then write manifest.json
    python -B archive/Team_Repo/sync_team_repo.py --team-repo ../ece284-final-project

    # check the copies against manifest.json (needs no access to the team repository)
    python -B archive/Team_Repo/sync_team_repo.py --verify

    # additionally check manifest.json against the team commits and report moved branches
    python -B archive/Team_Repo/sync_team_repo.py --verify --team-repo ../ece284-final-project

The script never deletes or overwrites a snapshot. To refresh one after the team branch
moved, delete its folder and run the import again.
"""
import argparse
import datetime
import hashlib
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "manifest.json"

# folder beside this script in archive/Team_Repo/ -> branch of the team repository
SNAPSHOTS = [
    ("onboard", "alpha-nlp"),
    ("differential", "part2-differential"),
    ("output_stationary", "output_stationary"),
    ("multicore", "alpha-scalable-multicore"),
    ("multicore_tb", "multicore-testbench"),
]
# Branches that are deliberately not copied, with the reason recorded in manifest.json.
# "contained_in" names the snapshot whose branch must stay a descendant of this branch.
NOT_IMPORTED = {
    "alpha-ax7020-onboard": {
        "reason": "alpha-nlp continues this branch (team baseline, board tests and Quartus runs) "
                  "and adds alpha/nlp, so the onboard snapshot holds all of its files.",
        "contained_in": "onboard",
    },
    "main": {
        "reason": "Outside references/ it differs from the alpha branches only in README.md and "
                  "CHANGELOG.md lines about references/, so the onboard snapshot already holds its content.",
    },
}
# Top-level entries of the team tree that are left out of every snapshot.
EXCLUDED = {
    "references": "course material and homework snapshots, not team work; this repository keeps "
                  "reference collections out of Git",
}


def is_excluded(path):
    return path.split("/", 1)[0] in EXCLUDED


def blob_id(data):
    return hashlib.sha1(b"blob %d\x00" % len(data) + data).hexdigest()


def same_content(data, sha):
    """True when data is the blob, exactly or after CRLF -> LF normalization."""
    return blob_id(data) == sha or blob_id(data.replace(b"\r\n", b"\n")) == sha


def git(team, *args):
    done = subprocess.run(["git", "-C", str(team)] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if done.returncode:
        raise SystemExit("git %s failed: %s" % (" ".join(args), done.stderr.decode("utf8", "replace").strip()))
    return done.stdout


def resolve(team, branch):
    for ref in ("refs/remotes/origin/" + branch, "refs/heads/" + branch):
        done = subprocess.run(["git", "-C", str(team), "rev-parse", "--verify", "--quiet", ref + "^{commit}"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if done.returncode == 0:
            return done.stdout.decode().strip()
    raise SystemExit("branch %s not found in %s" % (branch, team))


def is_ancestor(team, older, newer):
    done = subprocess.run(["git", "-C", str(team), "merge-base", "--is-ancestor", older, newer],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return done.returncode == 0


def tree_files(team, commit):
    """Return ({path: blob id}, total blob bytes) of the commit without the excluded paths."""
    files, size = {}, 0
    for entry in git(team, "ls-tree", "-r", "-l", "-z", commit).split(b"\x00"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        mode, kind, sha, length = meta.decode().split()
        path = path.decode("utf8")
        if is_excluded(path):
            continue
        if kind != "blob" or mode not in ("100644", "100755"):
            raise SystemExit("unsupported entry %s %s %s" % (mode, kind, path))
        files[path] = sha
        size += int(length)
    return files, size


def export_tree(team, commit, folder):
    """Write the commit's files as a checkout would; git archive applies the line-ending rules."""
    top = [name for name in git(team, "ls-tree", "--name-only", "-z", commit).decode("utf8").split("\x00")
           if name and not is_excluded(name)]
    data = git(team, "archive", "--format=tar", commit, *top)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member in archive:
            parts = Path(member.name).parts
            if member.name.startswith("/") or ".." in parts:
                raise SystemExit("unsafe archive member " + member.name)
            target = folder.joinpath(*parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.extractfile(member).read())
            elif member.type not in (tarfile.XGLTYPE, tarfile.XHDTYPE):
                raise SystemExit("unsupported archive member " + member.name)


def commit_info(team, commit):
    fields = git(team, "log", "-1", "--format=%H%n%T%n%cI%n%an%n%s", commit).decode("utf8").split("\n")
    return {"commit": fields[0], "tree": fields[1], "committed": fields[2],
            "author": fields[3], "subject": fields[4]}


def check_copy(folder, files):
    """Compare the files on disk with {path: blob id}; return a list of problems."""
    problems = []
    for path, sha in sorted(files.items()):
        target = folder / path
        if not target.is_file():
            problems.append("missing   " + path)
        elif not same_content(target.read_bytes(), sha):
            problems.append("different " + path)
    return problems


def do_import(team):
    manifest = json.loads(MANIFEST.read_text(encoding="utf8")) if MANIFEST.exists() else {}
    snapshots = manifest.get("snapshots", {})
    for name, branch in SNAPSHOTS:
        folder = HERE / name
        if folder.exists() and any(folder.iterdir()):
            print("KEEP    %-18s already present (delete the folder to re-import)" % name)
            continue
        commit = resolve(team, branch)
        files, size = tree_files(team, commit)
        export_tree(team, commit, folder)
        problems = check_copy(folder, files)
        written = sum(1 for path in folder.rglob("*") if path.is_file())
        if written != len(files):
            problems.append("%d files written, %d expected" % (written, len(files)))
        if problems:
            raise SystemExit("copy of %s does not match commit %s:\n  %s" % (name, commit, "\n  ".join(problems)))
        entry = {"branch": branch}
        entry.update(commit_info(team, commit))
        entry["file_count"] = len(files)
        entry["bytes"] = size
        entry["files"] = dict(sorted(files.items()))
        snapshots[name] = entry
        print("IMPORT  %-18s %s @ %s: %d files, %.1f MB" % (name, branch, commit[:7], len(files), size / 1048576))
    manifest = {
        "source": {
            "repository": git(team, "remote", "get-url", "origin").decode().strip(),
            "written": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "copy": "checkout form: content of the listed Git blobs, text files with the importing "
                    "platform's line endings",
        },
        "excluded": EXCLUDED,
        "not_imported": {branch: dict(info, commit=resolve(team, branch))
                         for branch, info in NOT_IMPORTED.items()},
        "snapshots": {name: snapshots[name] for name, _ in SNAPSHOTS if name in snapshots},
    }
    MANIFEST.write_bytes((json.dumps(manifest, indent=1, ensure_ascii=False) + "\n").encode("utf8"))
    print("WROTE   %s" % MANIFEST.name)


def do_verify(team):
    if not MANIFEST.exists():
        raise SystemExit("manifest.json not found; run the import first")
    manifest = json.loads(MANIFEST.read_text(encoding="utf8"))
    failed = False
    for name, entry in manifest["snapshots"].items():
        problems = check_copy(HERE / name, entry["files"])
        if team is not None:
            if tree_files(team, entry["commit"])[0] != entry["files"]:
                problems.append("manifest file list differs from commit " + entry["commit"])
            tip = resolve(team, entry["branch"])
            if tip != entry["commit"]:
                print("NOTE    %-18s branch %s moved to %s (snapshot is %s)" % (
                    name, entry["branch"], tip[:7], entry["commit"][:7]))
        if problems:
            failed = True
            print("FAIL    %-18s %d problem(s)" % (name, len(problems)))
            for line in problems[:20]:
                print("          " + line)
        else:
            print("OK      %-18s %s @ %s: %d files match %s" % (
                name, entry["branch"], entry["commit"][:7], entry["file_count"],
                "manifest.json and the team commit" if team is not None else "manifest.json"))
    if team is not None:
        for branch, entry in manifest.get("not_imported", {}).items():
            tip = resolve(team, branch)
            if tip != entry["commit"]:
                print("NOTE    branch %s (not imported) moved to %s" % (branch, tip[:7]))
            holder = manifest["snapshots"].get(entry.get("contained_in", ""))
            if holder and not is_ancestor(team, tip, holder["commit"]):
                print("NOTE    branch %s has commits that the %s snapshot (%s) does not contain" % (
                    branch, entry["contained_in"], holder["branch"]))
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--team-repo", type=Path,
                        help="local team clone, relative to the invocation directory; optional for --verify")
    parser.add_argument("--verify", action="store_true", help="check the copies instead of importing")
    args = parser.parse_args()
    team = args.team_repo.resolve() if args.team_repo else None
    if team is not None and not (team / ".git").exists():
        raise SystemExit("%s is not a Git clone" % team)
    if args.verify:
        return do_verify(team)
    if team is None:
        raise SystemExit("--team-repo is required to import")
    do_import(team)
    return do_verify(team)


if __name__ == "__main__":
    sys.exit(main())
