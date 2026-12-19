#!/usr/bin/env python3
"""The perd-factory tool, shared by the cloud sessions and the publisher.

Sessions run ``next``, ``start`` and ``pack``. The publisher runs ``pending``,
``apply``, ``publish`` and ``record`` from the protected ``main`` branch. A
session hands over a patch and a report. The repository, the commit, the fork
name and the workflow name always come from ``queue.json`` on ``main``, so a
session cannot redirect the publisher. Only the standard library is needed.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OWNER = os.environ.get("FACTORY_OWNER", "Mechtanium")
API = "https://api.github.com"
PERD_API = "https://api.perd.app"
VERSION = "0.1.0"
BRANCH = "perd"
BOT_NAME = "perd-factory"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
MAX_PATCH = 20 * 1024 * 1024
REQUIRED = ("workflow.py", "page.py", "perd.toml", "requirements.txt", "README.md", "CHANGELOG.md")
CLASSES = {"small", "medium", "large", "gpu_t4"}
REPORT_TEXT = ("summary", "result", "deviations", "data_terms", "review_notes")


class Stop(Exception):
    """A problem with a plain-language message and no traceback."""


# ----------------------------------------------------------------------- basics
def run(*command: str, cwd: Path | None = None, env: dict | None = None, data: bytes | None = None) -> bytes:
    done = subprocess.run(command, cwd=cwd, env=env, input=data, capture_output=True)
    if done.returncode:
        raise Stop(f"{' '.join(command[:3])} failed: {done.stderr.decode(errors='replace').strip()[-1500:]}")
    return done.stdout


def git(*arguments: str, cwd: Path | None = None, env: dict | None = None, data: bytes | None = None) -> str:
    return run("git", *arguments, cwd=cwd or ROOT, env=env, data=data).decode(errors="replace").strip()


def load_queue() -> dict[int, dict]:
    items = json.loads((ROOT / "queue.json").read_text())["items"]
    return {item["area"]: item for item in items}


def item_of(area: int) -> dict:
    item = load_queue().get(area)
    if item is None:
        raise Stop(f"Area {area} is not in queue.json.")
    if not item.get("repo"):
        raise Stop(f"Area {area} has no repository in queue.json.")
    return item


def slug(name: str) -> str:
    """The workflow ID that PERD derives from a name."""
    folded = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return f"wf_{folded}" if folded and folded[0].isdigit() else folded


def emit(**values: object) -> None:
    """Print values, and hand them to GitHub Actions if it is listening."""
    print(json.dumps(values, indent=2))
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a") as out:
            for name, value in values.items():
                text = str(value).lower() if isinstance(value, bool) else str(value)
                out.write(f"{name}={' '.join(text.split())}\n")


# ------------------------------------------------------------ ledger and branches
def refresh() -> None:
    # One fetch for both, because git fails on a pattern without any match.
    branches = [f"+refs/heads/{name}:refs/remotes/origin/{name}" for name in ("claude/*", "ledger")]
    git("fetch", "-q", "--prune", "--depth", "1", "origin", *branches)


def load_ledger() -> dict[int, dict]:
    text = git("show", "refs/remotes/origin/ledger:ledger.json")
    return {entry["area"]: entry for entry in json.loads(text)["entries"]}


def pushed_jobs() -> list[dict]:
    """Jobs on the claude/ branches, oldest first."""
    jobs = []
    refs = git(
        "for-each-ref", "--sort=committerdate", "--format=%(refname) %(objectname)", "refs/remotes/origin/claude"
    )
    for line in refs.splitlines():
        ref, sha = line.split()
        names = git("ls-tree", "-r", "--name-only", sha, "--", "jobs/")
        for name in names.splitlines():
            match = re.fullmatch(r"jobs/(\d{2})/report\.json", name)
            if match:
                branch = ref.removeprefix("refs/remotes/origin/")
                jobs.append({"area": int(match[1]), "branch": branch, "sha": sha})
    return jobs


def read_job(sha: str, area: int) -> tuple[dict, bytes]:
    folder = f"jobs/{area:02d}"
    report = check_report(json.loads(run("git", "show", f"{sha}:{folder}/report.json", cwd=ROOT)), area)
    patch = run("git", "show", f"{sha}:{folder}/change.patch", cwd=ROOT) if report["ready"] else b""
    if len(patch) > MAX_PATCH:
        raise Stop(f"The patch is larger than {MAX_PATCH // 2**20} MB.")
    return report, patch


def check_report(report: dict, area: int) -> dict:
    if not isinstance(report, dict) or report.get("area") != area:
        raise Stop(f"report.json must be an object with area {area}.")
    if not isinstance(report.get("ready"), bool):
        raise Stop("report.json needs ready, true or false.")
    for name in REPORT_TEXT:
        if not isinstance(report.get(name), str) or not report[name].strip():
            raise Stop(f"report.json needs a text for {name}.")
        if len(report[name]) > 3000:
            raise Stop(f"{name} in report.json is longer than 3,000 characters.")
    return report


# ------------------------------------------------------------------- session side
def command_next(args: argparse.Namespace) -> None:
    refresh()
    taken = set(load_ledger()) | {job["area"] for job in pushed_jobs()}
    for area, item in load_queue().items():
        if args.area not in (None, area):
            continue
        if item["status"] == "ready" and (area not in taken or args.area == area):
            print(json.dumps(item, indent=2, ensure_ascii=False))
            return
    raise Stop("No repository is ready in the queue.")


def command_start(args: argparse.Namespace) -> None:
    item = item_of(args.area)
    checkout(item, Path(args.folder))
    print(f"{item['repo']} at {item['commit'][:12]} is in {args.folder}, on the branch {BRANCH}.")


def checkout(item: dict, folder: Path) -> None:
    if folder.exists() and any(folder.iterdir()):
        raise Stop(f"{folder} is not empty.")
    folder.mkdir(parents=True, exist_ok=True)
    git("init", "-q", "-b", BRANCH, cwd=folder)
    git("fetch", "-q", f"https://github.com/{item['repo']}.git", item["commit"], cwd=folder)
    git("reset", "-q", "--hard", item["commit"], cwd=folder)


def command_pack(args: argparse.Namespace) -> None:
    item, folder = item_of(args.area), Path(args.folder)
    job = ROOT / "jobs" / f"{args.area:02d}"
    path = job / "report.json"
    if not path.exists():
        raise Stop(f"Write {path.relative_to(ROOT)} first.")
    report = check_report(json.loads(path.read_text()), args.area)
    if report["ready"]:
        git("add", "-A", cwd=folder)
        check_tree(item, folder)
        patch = run("git", "diff", "--cached", "--binary", "--full-index", "--no-renames", item["commit"], cwd=folder)
        if len(patch) > MAX_PATCH:
            raise Stop(f"The patch is larger than {MAX_PATCH // 2**20} MB. Leave data and weights out of it.")
        (job / "change.patch").write_bytes(patch)
    print(f"jobs/{args.area:02d} is ready to commit and push on a claude/ branch.")


def check_tree(item: dict, folder: Path) -> None:
    """Refuse a rework outside the rules, from the index of ``folder``."""
    for line in git("diff", "--cached", "--raw", "--no-renames", "--abbrev=40", item["commit"], cwd=folder).splitlines():
        head, name = line.split("\t", 1)
        mode, status = head.split()[1], head.split()[4]
        if name.startswith(".github/"):
            raise Stop(f"{name} changes, and the rework must leave .github/ alone.")
        if mode in ("120000", "160000"):
            raise Stop(f"{name} is a link or a submodule, and the rework must not add one.")
        if status == "D" and name == item["licence_file"]:
            raise Stop(f"{name} is the licence of the original and must stay.")
    files = set(git("ls-files", cwd=folder).splitlines())
    missing = [name for name in REQUIRED if name not in files]
    if missing:
        raise Stop(f"The rework has no {', '.join(missing)}.")
    if not any(re.fullmatch(r"tests/(.+/)?test_\w+\.py", name) for name in files):
        raise Stop("The rework has no tests.")
    try:
        config = tomllib.loads((folder / "perd.toml").read_text())
    except tomllib.TOMLDecodeError as error:
        raise Stop(f"perd.toml does not parse: {error}") from None
    if config.get("compute", {}).get("class") not in CLASSES:
        raise Stop(f"perd.toml needs a compute class from {', '.join(sorted(CLASSES))}.")


# ----------------------------------------------------------------- publisher side
def command_pending(args: argparse.Namespace) -> None:
    refresh()
    done = load_ledger()
    queue = load_queue()
    for job in pushed_jobs():
        area = job["area"]
        wanted = area == args.area if args.area else area not in done
        if wanted and queue.get(area, {}).get("status") == "ready":
            try:
                ready = read_job(job["sha"], area)[0]["ready"]
            except (Stop, ValueError) as error:
                emit(**job, ready=False, problem=str(error)[:300])
                return
            emit(**job, ready=ready, problem="")
            return
    emit(area="", branch="", sha="", ready=False, problem="")


def apply_job(area: int, sha: str, folder: Path) -> tuple[dict, dict, str]:
    """Rebuild the reworked repository as one commit on the original."""
    item = item_of(area)
    report, patch = read_job(sha, area)
    if not report["ready"]:
        raise Stop("The session marked the rework as not ready.")
    checkout(item, folder)
    git("apply", "--index", "--binary", "--whitespace=nowarn", "-", cwd=folder, data=patch)
    check_tree(item, folder)
    when = git("show", "-s", "--format=%cI", sha)
    identity = {
        "GIT_AUTHOR_NAME": BOT_NAME,
        "GIT_AUTHOR_EMAIL": BOT_EMAIL,
        "GIT_AUTHOR_DATE": when,
        "GIT_COMMITTER_NAME": BOT_NAME,
        "GIT_COMMITTER_EMAIL": BOT_EMAIL,
        "GIT_COMMITTER_DATE": when,
    }
    message = f"Rework {item['repo']} into a PERD workflow\n\n{report['summary'].strip()}\n"
    git("commit", "-q", "--no-verify", "-F", "-", cwd=folder, env={**os.environ, **identity}, data=message.encode())
    return item, report, git("rev-parse", "HEAD", cwd=folder)


def command_apply(args: argparse.Namespace) -> None:
    _, _, commit = apply_job(args.area, args.sha, Path(args.folder))
    emit(commit=commit)


def github(method: str, path: str, token: str, body: dict | None = None) -> tuple[int, dict]:
    request = urllib.request.Request(
        API + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "User-Agent": BOT_NAME,
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read() or b"{}")
        except ValueError:
            return error.code, {}


def make_fork(item: dict, token: str, pause: float = 5.0) -> str:
    """Create the fork, or find the one an earlier run made."""
    full_name = f"{OWNER}/{item['fork']}"
    status, fork = github(
        "POST", f"/repos/{item['repo']}/forks", token, {"name": item["fork"], "default_branch_only": True}
    )
    if status not in (200, 202):
        raise Stop(f"GitHub refused the fork of {item['repo']} ({status}): {fork.get('message', '')}")
    if fork["full_name"].lower() != full_name.lower():
        raise Stop(f"{OWNER} already has a fork of {item['repo']}, named {fork['full_name']}.")
    for _ in range(60):
        status, fork = github("GET", f"/repos/{full_name}", token)
        if status == 200 and github("GET", f"/repos/{full_name}/commits/{item['commit']}", token)[0] == 200:
            break
        time.sleep(pause)
    else:
        raise Stop(f"{full_name} did not become ready.")
    if fork.get("private") or (fork.get("parent") or {}).get("full_name", "").lower() != item["repo"].lower():
        raise Stop(f"{full_name} is not a public fork of {item['repo']}.")
    return full_name


def push_fork(full_name: str, folder: Path, commit: str, token: str) -> None:
    """Push to the ``perd`` branch, replacing only a commit of this publisher."""
    lease = ""
    status, tip = github("GET", f"/repos/{full_name}/branches/{BRANCH}", token)
    if status == 200:
        if tip["commit"]["sha"] == commit:
            return
        if tip["commit"]["commit"]["committer"]["email"] != BOT_EMAIL:
            raise Stop(f"The branch {BRANCH} of {full_name} holds work that is not the publisher's.")
        lease = tip["commit"]["sha"]
    secret = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {secret}",
    }
    target = f"https://github.com/{full_name}.git"
    options = [f"--force-with-lease=refs/heads/{BRANCH}:{lease}"]
    git("push", "-q", *options, target, f"{commit}:refs/heads/{BRANCH}", cwd=folder, env=env)
    status, answer = github("PATCH", f"/repos/{full_name}", token, {"default_branch": BRANCH})
    if status != 200:
        raise Stop(f"GitHub refused {BRANCH} as the default branch ({status}): {answer.get('message', '')}")


def publish_workflow(item: dict, full_name: str, commit: str, key: str) -> dict:
    """Publish privately. This tool has no way to publish publicly."""
    env = {**os.environ, "PERD_API_KEY": key, "PERD_API_URL": PERD_API}
    env.pop("FORK_TOKEN", None)
    done = subprocess.run(
        [sys.executable, "-m", "perd", "workflow", "publish", "--git", f"https://github.com/{full_name}"]
        + ["--ref", commit, "--name", item["name"], "--version", VERSION],
        env=env,
        stdout=subprocess.PIPE,
    )
    if done.returncode:
        raise Stop("PERD refused the publish. The build log above names the reason.")
    return json.loads(done.stdout.decode().strip().splitlines()[-1])


def command_publish(args: argparse.Namespace) -> None:
    token, key = os.environ.get("FORK_TOKEN", ""), os.environ.get("PERD_API_KEY", "")
    if not token or not key:
        emit(stage="setup")
        raise Stop("The environment publish lacks FORK_TOKEN or PERD_API_KEY.")
    emit(stage="rework")
    item, _, commit = apply_job(args.area, args.sha, Path(args.folder))
    emit(stage="fork", commit=commit)
    full_name = make_fork(item, token)
    push_fork(full_name, Path(args.folder), commit, token)
    emit(stage="publish", fork=full_name)
    published = publish_workflow(item, full_name, commit, key)
    emit(stage="done", workflow_id=published["workflow_id"], version=published["version"])


def command_record(args: argparse.Namespace) -> None:
    """Write the outcome to the ledger branch."""
    refresh()
    item = item_of(args.area)
    try:
        report = read_job(args.sha, args.area)[0]
    except (Stop, ValueError):
        report = {}
    entry = {
        "area": args.area,
        "title": item["title"],
        "status": args.status,
        "stage": args.stage,
        "upstream": f"{item['repo']}@{item['commit']}",
        "fork": args.fork,
        "commit": args.commit,
        "workflow_id": args.workflow_id,
        "version": VERSION if args.status == "published" else "",
        "reviewed": False,
        "run": args.run,
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        **{name: report.get(name, "") for name in REPORT_TEXT},
    }
    folder = Path(args.folder)
    git("worktree", "add", "-q", "--force", "--detach", str(folder.resolve()), "refs/remotes/origin/ledger")
    entries = {**load_ledger(), args.area: entry}
    write_ledger(folder, entries)
    identity = ("-c", f"user.name={BOT_NAME}", "-c", f"user.email={BOT_EMAIL}")
    git("add", "-A", cwd=folder)
    git(*identity, "commit", "-q", "-m", f"Area {args.area:02d} {args.status}, {item['title']}", cwd=folder)
    git("push", "-q", "origin", "HEAD:refs/heads/ledger", cwd=folder)
    print(f"Area {args.area} is recorded as {args.status}.")


def write_ledger(folder: Path, entries: dict[int, dict]) -> None:
    ordered = [entries[area] for area in sorted(entries)]
    (folder / "ledger.json").write_text(json.dumps({"entries": ordered}, indent=2, ensure_ascii=False) + "\n")
    cell = lambda text: " ".join(str(text).split()).replace("|", "\\|")  # noqa: E731
    lines = ["# Ledger", "", "| Area | Title | Status | Workflow | Fork | Result | Reviewed |", "|" + " --- |" * 7]
    for e in ordered:
        fork = f"[{e['fork']}](https://github.com/{e['fork']})" if e["fork"] else ""
        status = e["status"] + (f" ({e['stage']})" if e["status"] == "failed" else "")
        values = (e["area"], e["title"], status, e["workflow_id"], fork, e["result"], "yes" if e["reviewed"] else "no")
        lines.append("| " + " | ".join(map(cell, values)) + " |")
    (folder / "README.md").write_text("\n".join(lines) + "\n")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, action, *options: str) -> None:
        sub = commands.add_parser(name, help=(action.__doc__ or "").split(".")[0])
        sub.set_defaults(action=action)
        for option in options:
            if option == "area?":
                sub.add_argument("--area", type=lambda text: int(text) if text else None, default=None)
            elif option == "area":
                sub.add_argument("area", type=int)
            elif option.startswith("--"):
                sub.add_argument(option, default="")
            else:
                sub.add_argument(option)

    add("next", command_next, "area?")
    add("start", command_start, "area", "folder")
    add("pack", command_pack, "area", "folder")
    add("pending", command_pending, "area?")
    add("apply", command_apply, "area", "sha", "folder")
    add("publish", command_publish, "area", "sha", "folder")
    add(
        "record", command_record, "area", "sha", "folder", "status",
        "--stage", "--fork", "--commit", "--workflow-id", "--run",
    )  # fmt: skip
    args = parser.parse_args(argv)
    try:
        args.action(args)
    except Stop as stop:
        print(f"factory: {stop}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
