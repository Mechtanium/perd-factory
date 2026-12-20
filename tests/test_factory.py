"""The factory tool, with real git repositories and a stand-in for GitHub."""

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


f = load("factory")

REPORT = {"area": 7, "ready": True, **{name: f"text of {name}" for name in f.REPORT_TEXT}}
REWORK = {name: "x = 1\n" for name in f.REQUIRED} | {
    "perd.toml": '[compute]\nclass = "small"\n',
    "tests/test_it.py": "def test_it(): pass\n",
}


def sh(*command, cwd):
    identity = {f"GIT_{role}_{part}": f"t{at}" for role in ("AUTHOR", "COMMITTER") for part, at in (("NAME", ""), ("EMAIL", "@t"))}
    return subprocess.run(command, cwd=cwd, check=True, capture_output=True, text=True, env={**os.environ, **identity}).stdout.strip()


def write(folder, files):
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)


@pytest.fixture
def factory(tmp_path, monkeypatch):
    """An upstream repository, a factory origin and a clone of it."""
    upstream = tmp_path / "upstream"
    write(upstream, {"model.py": "y = 2\n", "LICENSE": "MIT\n", "README.md": "original\n", ".github/workflows/a.yml": "a"})
    sh("git", "init", "-q", "-b", "main", cwd=upstream)
    sh("git", "add", "-A", cwd=upstream)
    sh("git", "commit", "-qm", "original", cwd=upstream)
    item = {
        "area": 7, "title": "Test area", "status": "ready", "repo": "someone/model", "licence_file": "LICENSE",
        "commit": sh("git", "rev-parse", "HEAD", cwd=upstream), "fork": "perd-model", "name": "Model",
    }  # fmt: skip
    origin, clone = tmp_path / "origin.git", tmp_path / "clone"
    sh("git", "init", "-q", "--bare", "-b", "main", str(origin), cwd=tmp_path)
    sh("git", "clone", "-q", str(origin), str(clone), cwd=tmp_path)
    write(clone, {"queue.json": json.dumps({"items": [item, {**item, "area": 8, "title": "Later"}]})})
    sh("git", "add", "-A", cwd=clone)
    sh("git", "commit", "-qm", "queue", cwd=clone)
    sh("git", "push", "-q", "origin", "HEAD:main", cwd=clone)
    write(clone, {"ledger.json": '{"entries": []}'})
    sh("git", "checkout", "-q", "--orphan", "ledger", cwd=clone)
    sh("git", "add", "ledger.json", cwd=clone)
    sh("git", "commit", "-qm", "ledger", cwd=clone)
    sh("git", "push", "-q", "origin", "ledger", cwd=clone)
    sh("git", "checkout", "-qf", "main", cwd=clone)
    monkeypatch.setattr(f, "ROOT", clone)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{upstream}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://github.com/someone/model.git")
    return clone


def push_job(clone, tmp_path, changes=REWORK, report=REPORT, branch="claude/any-name"):
    work = tmp_path / f"work{len(list(tmp_path.iterdir()))}"
    assert f.main(["start", "7", str(work)]) == 0
    write(work, changes)
    write(clone, {"jobs/07/report.json": json.dumps(report)})
    code = f.main(["pack", "7", str(work)])
    if code == 0:
        sh("git", "checkout", "-q", "-B", branch, cwd=clone)
        sh("git", "add", "jobs", cwd=clone)
        sh("git", "commit", "-qm", "job", cwd=clone)
        sh("git", "push", "-qf", "origin", branch, cwd=clone)
        sh("git", "checkout", "-q", "main", cwd=clone)
    return code


def output(capsys):
    said = capsys.readouterr()
    assert said.out, said.err
    return json.loads(said.out)


def test_next_skips_pushed_and_recorded_areas(factory, tmp_path, capsys):
    f.main(["next"])
    assert output(capsys)["area"] == 7
    push_job(factory, tmp_path)
    capsys.readouterr()
    f.main(["next"])
    assert output(capsys)["area"] == 8


def test_a_job_travels_from_the_session_to_the_publisher(factory, tmp_path, capsys):
    assert push_job(factory, tmp_path, {**REWORK, "data.bin": "\x00\x01"}) == 0
    capsys.readouterr()
    f.main(["pending"])
    job = output(capsys)
    assert (job["area"], job["ready"], job["branch"]) == (7, True, "claude/any-name")
    commits = []
    for name in ("a", "b"):
        assert f.main(["apply", "7", job["sha"], str(tmp_path / name)]) == 0
        commits.append(output(capsys)["commit"])
    assert commits[0] == commits[1]  # the tested commit is the published one
    assert (tmp_path / "a" / "data.bin").read_text() == "\x00\x01"
    assert (tmp_path / "a" / "model.py").exists()


@pytest.mark.parametrize(
    "changes, message",
    [
        ({k: v for k, v in REWORK.items() if k != "page.py"}, "no page.py"),
        ({k: v for k, v in REWORK.items() if not k.startswith("tests")}, "no tests"),
        ({**REWORK, ".github/workflows/a.yml": "b"}, "leave .github/ alone"),
        ({**REWORK, "perd.toml": '[compute]\nclass = "huge"\n'}, "compute class"),
        ({**REWORK, "perd.toml": "[compute"}, "does not parse"),
    ],
)
def test_pack_refuses_a_rework_outside_the_rules(factory, tmp_path, capsys, changes, message):
    assert push_job(factory, tmp_path, changes) == 1
    assert message in capsys.readouterr().err


def test_the_publisher_repeats_the_checks_on_a_forged_patch(factory, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(f, "check_tree", lambda *_: None)
    push_job(factory, tmp_path, {**REWORK, ".github/workflows/a.yml": "steal"})
    monkeypatch.undo()
    monkeypatch.setattr(f, "ROOT", factory)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{tmp_path / 'upstream'}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://github.com/someone/model.git")
    sha = sh("git", "rev-parse", "claude/any-name", cwd=factory)
    assert f.main(["apply", "7", sha, str(tmp_path / "out")]) == 1
    assert "leave .github/ alone" in capsys.readouterr().err


def test_links_and_a_missing_licence_are_refused(factory, tmp_path, capsys):
    for number, change in enumerate(("link", "licence")):
        work = tmp_path / f"w{number}"
        f.main(["start", "7", str(work)])
        write(work, REWORK)
        if change == "link":
            (work / "secret").symlink_to("/etc/passwd")
        else:
            (work / "LICENSE").unlink()
        write(factory, {"jobs/07/report.json": json.dumps(REPORT)})
        assert f.main(["pack", "7", str(work)]) == 1
    errors = capsys.readouterr().err
    assert "secret is a link" in errors and "LICENSE is the licence" in errors


def test_a_session_can_decline_and_a_broken_report_is_named(factory, tmp_path, capsys):
    push_job(factory, tmp_path, report={**REPORT, "ready": False})
    capsys.readouterr()
    f.main(["pending"])
    job = output(capsys)
    assert (job["area"], job["ready"], job["problem"]) == (7, False, "")
    sh("git", "checkout", "-q", "claude/any-name", cwd=factory)
    write(factory, {"jobs/07/report.json": '{"area": 7}'})
    sh("git", "commit", "-qam", "broken", cwd=factory)
    sh("git", "push", "-q", "origin", "claude/any-name", cwd=factory)
    f.main(["pending"])
    assert "needs ready" in output(capsys)["problem"]


def test_record_writes_the_ledger_and_ends_the_job(factory, tmp_path, capsys):
    push_job(factory, tmp_path, report={**REPORT, "result": "RMSE 5 | naive 6"})
    sha = sh("git", "rev-parse", "claude/any-name", cwd=factory)
    options = ["--fork", "Mechtanium/perd-model", "--workflow-id", "model", "--commit", "abc", "--stage", "done"]
    assert f.main(["record", "7", sha, str(tmp_path / "ledger"), "published", *options]) == 0
    f.refresh()
    entry = f.load_ledger()[7]
    assert (entry["status"], entry["workflow_id"], entry["reviewed"]) == ("published", "model", False)
    table = sh("git", "show", "origin/ledger:README.md", cwd=factory)
    assert "RMSE 5 \\| naive 6" in table
    capsys.readouterr()
    f.main(["pending"])
    assert output(capsys)["area"] == ""
    f.main(["pending", "--area", "7"])  # a rerun by hand
    assert output(capsys)["area"] == 7


class GitHub:
    """Answers of the GitHub API, by method and path."""

    def __init__(self, **answers):
        self.answers, self.calls = answers, []

    def __call__(self, method, path, token, body=None):
        self.calls.append((method, path, body))
        for key, answer in self.answers.items():
            verb, _, end = key.partition("_")
            if verb == method and path.endswith(end.replace("_", "/") if end else ""):
                return answer
        return 200, {}


ITEM = {"repo": "someone/model", "fork": "perd-model", "commit": "c0"}
FORK = {"full_name": "Mechtanium/perd-model", "private": False, "parent": {"full_name": "someone/model"}}


def test_the_fork_must_have_the_queued_name_and_parent(monkeypatch):
    monkeypatch.setattr(f, "github", GitHub(POST_forks=(202, FORK), GET=(200, FORK)))
    assert f.make_fork(ITEM, "t", 0) == "Mechtanium/perd-model"
    other = {**FORK, "full_name": "Mechtanium/older"}
    monkeypatch.setattr(f, "github", GitHub(POST_forks=(202, other)))
    with pytest.raises(f.Stop, match="already has a fork"):
        f.make_fork(ITEM, "t", 0)
    monkeypatch.setattr(f, "github", GitHub(POST_forks=(403, {"message": "no"})))
    with pytest.raises(f.Stop, match="refused the fork"):
        f.make_fork(ITEM, "t", 0)
    stranger = {**FORK, "parent": {"full_name": "other/model"}}
    monkeypatch.setattr(f, "github", GitHub(POST_forks=(202, FORK), GET=(200, stranger)))
    with pytest.raises(f.Stop, match="not a public fork"):
        f.make_fork(ITEM, "t", 0)


def test_a_push_never_replaces_the_work_of_another_author(monkeypatch, tmp_path):
    tip = {"commit": {"sha": "other", "commit": {"committer": {"email": "ame@example.com"}}}}
    monkeypatch.setattr(f, "github", GitHub(GET=(200, tip)))
    monkeypatch.setattr(f, "git", lambda *a, **k: pytest.fail("pushed"))
    with pytest.raises(f.Stop, match="not the publisher's"):
        f.push_fork("Mechtanium/perd-model", tmp_path, "new", "t")


def test_the_token_stays_out_of_the_command_line(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(f, "github", lambda method, *a: (404, {}) if method == "GET" else (200, {}))
    monkeypatch.setattr(f, "git", lambda *a, **k: seen.update(command=a, env=k["env"]))
    f.push_fork("Mechtanium/perd-model", tmp_path, "new", "ghp_secret")
    assert "ghp_secret" not in " ".join(seen["command"])
    assert "--force-with-lease=refs/heads/perd:" in seen["command"]


def test_publish_stops_before_any_change_without_the_secrets(factory, tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("FORK_TOKEN", raising=False)
    monkeypatch.delenv("PERD_API_KEY", raising=False)
    monkeypatch.setattr(f, "github", lambda *a, **k: pytest.fail("called GitHub"))
    assert f.main(["publish", "7", "0" * 40, str(tmp_path / "p")]) == 1
    assert '"stage": "setup"' in capsys.readouterr().out


def test_the_real_queue_is_consistent():
    items = json.loads((ROOT / "queue.json").read_text())["items"]
    assert [item["area"] for item in items] == sorted({item["area"] for item in items})
    ready = [item for item in items if item["status"] == "ready"]
    for item in ready:
        assert len(item["commit"]) == 40 and item["licence"] and item["licence_file"] and item["task"]
        assert item["fork"].startswith("perd-")
    for key in ("repo", "fork"):
        values = [item[key].lower() for item in ready]
        assert len(values) == len(set(values)), key
    ids = [f.slug(item["name"]) for item in ready]
    assert len(ids) == len(set(ids))


def test_the_readable_queue_is_current():
    items = json.loads((ROOT / "queue.json").read_text())["items"]
    assert (ROOT / "QUEUE.md").read_text() == load("queue_table").render(items), "run python3 scripts/queue_table.py"


def test_a_push_starts_the_publisher_without_handing_it_keys():
    pushed, publish = ((ROOT / ".github/workflows" / name).read_text() for name in ("pushed.yml", "publish.yml"))
    assert "\nname: pushed\n" in pushed and "workflows: [pushed]" in publish, "the two workflows must share the name"
    assert 'branches: ["claude/**"]' in pushed
    assert "permissions: {}" in pushed and "secrets." not in pushed and "environment:" not in pushed
    assert "push" not in publish.split("\non:\n")[1].split("\npermissions:")[0].split(), "a push must not start it directly"
