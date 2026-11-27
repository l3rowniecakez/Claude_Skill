#!/usr/bin/env python3
"""Copy finished REQ .md files of one feature into the local clone of the Gitblit repo speckit/newcoregroup,
so the developer can commit/push them later (/git-commit-push). This script NEVER runs git add/commit/push.

  <WS>/specs/<FEATURE>/req/**   (minus _evidence/)
      -> <REPO>/speckit-grouplife-legacy/<Group>/<AppName>/<FEATURE>/req/**

<Group>/<AppName> are taken from the workspace path (<WORKDIR>/<Group>/<AppName>).

Repo resolution (first hit wins) — NO machine-specific default path; the skill is installed on many machines:
  --repo PATH  >  env GROUPLIFE_SPECKIT_REPO  >  per-machine config ~/.config/grouplife-speckit/repo.json {"repo": PATH}
Nothing configured / path invalid -> exit 2 need_repo: the skill must ASK the caller for the path (never guess, never clone itself),
then rerun with --repo PATH --save (saves it to the per-machine config so later runs on this machine don't ask again).
A repo is accepted only if `git remote get-url origin` points at .../speckit/newcoregroup(.git) (ssh or http, any username).

Usage:
  copy_to_repo.py check [--repo PATH] [--save]                 -> preflight: is the repo resolvable on this machine? (no copy)
  copy_to_repo.py <WS> <FEATURE> [--repo PATH] [--save] [--create-group] [--dry]

Exit codes (always prints JSON):
  0 ok
  2 need_repo      -> no valid clone resolved; ask the user for the path (or have them clone it via /git-clone), rerun with --repo PATH --save
  3 need_confirm   -> <Group> or <AppName> folder does not exist yet under speckit-grouplife-legacy/; ask the user, rerun with --create-group
  1 error          -> bad args / missing source folder
"""
import sys, os, json, shutil, subprocess, filecmp
for _s in (sys.stdin, sys.stdout, sys.stderr):
    _s.reconfigure(encoding="utf-8")

EXPECTED_REMOTE = "speckit/newcoregroup"
CONFIG = os.path.join(os.path.expanduser("~"), ".config", "grouplife-speckit", "repo.json")
LEGACY_DIR = "speckit-grouplife-legacy"
SKIP_DIRS = {"_evidence"}


def out(code, **kw):
    print(json.dumps(kw, ensure_ascii=False, indent=2))
    sys.exit(code)


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8")
    return r.stdout.strip() if r.returncode == 0 else None


def remote_ok(repo):
    url = git(repo, "remote", "get-url", "origin") if os.path.isdir(repo) else None
    if not url:
        return False, url
    norm = url.rstrip("/").removesuffix(".git").lower()
    return norm.endswith(EXPECTED_REMOTE), url


def configured_repo():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            return json.load(f).get("repo")
    except (OSError, ValueError):
        return None


def save_repo(path):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump({"repo": path}, f, ensure_ascii=False, indent=2)


def resolve_repo(explicit):
    if explicit:
        cand, source = explicit, "--repo"
    elif os.environ.get("GROUPLIFE_SPECKIT_REPO"):
        cand, source = os.environ["GROUPLIFE_SPECKIT_REPO"], "env GROUPLIFE_SPECKIT_REPO"
    elif configured_repo():
        cand, source = configured_repo(), CONFIG
    else:
        return None, {"source": None, "config": CONFIG, "reason": "no repo configured on this machine"}
    path = os.path.abspath(os.path.expanduser(cand))
    ok, url = remote_ok(path)
    info = {"source": source, "path": path, "exists": os.path.isdir(path), "origin": url}
    if not ok:
        info["reason"] = "path is not a clone of speckit/newcoregroup" if os.path.isdir(path) else "path does not exist"
    return (path if ok else None), info


def need_repo(info):
    out(2, status="need_repo", tried=info, expected_remote=f"ssh://<user>@10.100.2.187:29418/{EXPECTED_REMOTE}.git",
        hint="ASK the caller where their clone of speckit/newcoregroup is (or ask them to clone it via /git-clone first); "
             "never guess or clone yourself. Then rerun with --repo PATH --save")


def main():
    a = [x for x in sys.argv[1:]]
    flags = {x for x in a if x in ("--create-group", "--dry", "--save")}
    repo_arg = None
    if "--repo" in a:
        i = a.index("--repo")
        if i + 1 >= len(a):
            out(1, status="error", error="--repo needs a path")
        repo_arg = a[i + 1]
        del a[i:i + 2]
    pos = [x for x in a if x not in flags]
    if pos == ["check"]:
        repo, info = resolve_repo(repo_arg)
        if not repo:
            need_repo(info)
        if "--save" in flags:
            save_repo(repo)
        out(0, status="ok", repo=repo, source=info["source"], origin=info["origin"],
            branch=git(repo, "branch", "--show-current"), saved=("--save" in flags), config=CONFIG)
    if len(pos) != 2:
        out(1, status="error", error=__doc__)
    ws, feature = os.path.abspath(os.path.expanduser(pos[0])), pos[1]
    src = os.path.join(ws, "specs", feature, "req")
    if not os.path.isdir(src):
        out(1, status="error", error=f"source folder not found: {src}")
    app, group = os.path.basename(ws), os.path.basename(os.path.dirname(ws))

    repo, info = resolve_repo(repo_arg)
    if not repo:
        need_repo(info)
    if "--save" in flags:
        save_repo(repo)

    legacy = os.path.join(repo, LEGACY_DIR)
    group_dir, app_dir = os.path.join(legacy, group), os.path.join(legacy, group, app)
    missing = [p for p in (legacy, group_dir, app_dir) if not os.path.isdir(p)]
    if missing and "--create-group" not in flags:
        out(3, status="need_confirm", repo=repo, missing_dirs=missing,
            hint="folder for this Group/App does not exist yet in the repo; confirm with the user, then rerun with --create-group")

    dest = os.path.join(app_dir, feature, "req")
    dry = "--dry" in flags
    created, updated, unchanged, src_rel = [], [], [], set()
    for root, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for f in sorted(files):
            if not f.lower().endswith(".md"):
                continue
            s = os.path.join(root, f)
            rel = os.path.relpath(s, src)
            src_rel.add(rel)
            d = os.path.join(dest, rel)
            if os.path.exists(d):
                if filecmp.cmp(s, d, shallow=False):
                    unchanged.append(rel)
                    continue
                updated.append(rel)
            else:
                created.append(rel)
            if not dry:
                os.makedirs(os.path.dirname(d), exist_ok=True)
                shutil.copyfile(s, d)

    stale = []
    if os.path.isdir(dest):
        for root, dirs, files in os.walk(dest):
            for f in files:
                rel = os.path.relpath(os.path.join(root, f), dest)
                if rel not in src_rel:
                    stale.append(rel)

    branch = git(repo, "branch", "--show-current")
    status = git(repo, "status", "--short", "--", os.path.relpath(dest, repo)) if os.path.isdir(dest) else ""
    warnings = []
    if branch in ("master", "main"):
        warnings.append(f"repo is on '{branch}' — files copied but commit should go to a ticket/N branch; tell the user")
    out(0, status="ok" if not dry else "dry_run", repo=repo, repo_source=info["source"], branch=branch, dest=dest,
        created=created, updated=updated, unchanged=unchanged, stale=sorted(stale),
        git_status=(status or "").splitlines(), warnings=warnings,
        note="not committed/pushed — developer commits later via /git-commit-push")


if __name__ == "__main__":
    main()
