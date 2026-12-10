"""The demo page's build in Docker, for a machine without Node.js (page_build.py, DR-389): the container's arguments,
the start that runs it, the record that keeps its image for `remove --everything`, and the demo scripts that call it.
Against a stand-in Docker, but the last test, which builds the real page in the real image (marked `docker`)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from pda.install import check, page_build, remove, start
from pda.install.tests.conftest import ALL, agent, codes_of

ROOT = Path(__file__).resolve().parents[3]
REF = remove.digest_ref(page_build.IMAGE)


def _applied(capsys, answers: dict) -> None:
    pairs = [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in answers.items()]
    assert agent(capsys, "answer", *pairs)["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0


def _runs(docker) -> list[list[str]]:
    return [c for c in docker.calls() if c[:1] == ["run"] and page_build.IMAGE in c]


def _record_of(clone) -> dict:
    return json.loads((clone / "build" / "install" / "project.json").read_text(encoding="utf-8"))


# --- the container -------------------------------------------------------------------------------------------------

def test_the_image_is_pinned_by_its_digest_in_the_range_the_page_is_built_with():
    name, _, digest = page_build.IMAGE.partition("@")
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
    version = re.fullmatch(r"node:(\d+\.\d+\.\d+)-slim", name)
    assert version and check.node_fits("v" + version.group(1))
    engines = json.loads((ROOT / "web" / "app" / "package.json").read_text(encoding="utf-8"))["engines"]["node"]
    assert engines == "^22.22.2 || ^24.15.0 || >=26.0.0", "check.NODE and this image follow package.json's range"


def _without_name(argv: list[str]) -> list[str]:
    i = argv.index("--name")
    return argv[:i] + argv[i + 2:]


def test_the_clone_is_read_only_but_dist_and_no_script_or_privilege_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(page_build, "rootless", lambda env=None: False)
    app = tmp_path / "web" / "app"
    argv = page_build.argv(app, {})
    mounts = [argv[i + 1] for i, a in enumerate(argv) if a == "--mount"]
    assert mounts == [page_build._mount(app, "/src", True), page_build._mount(app / "dist", "/out", False)]
    assert mounts[0].endswith(",dst=/src,readonly") and mounts[1].endswith(",dst=/out")
    assert argv[:4] == ["run", "--rm", "--name", "ark-page-build"] and "no-new-privileges" in argv
    assert "--privileged" not in argv and "--network" not in argv and "-v" not in argv and "--volume" not in argv
    assert argv[argv.index("--user") + 1] == page_build.user({}) not in ("0", "0:0", "root")
    assert argv[-3:] == [page_build.IMAGE, "-c", page_build.SCRIPT]
    assert "npm ci --no-audit --no-fund --ignore-scripts" in page_build.SCRIPT
    # the build runs in the container's own copy, without the clone's node_modules or dist
    assert "cd /tmp/app" in page_build.SCRIPT and "node_modules|dist" in page_build.SCRIPT


def test_a_comma_or_a_quote_in_the_clone_s_path_stays_the_path_s():
    field = page_build._mount(Path('/srv/x,y"z/web/app'), "/src", True).split(",dst=")[0]
    assert field == 'type=bind,"src=' + str(Path('/srv/x,y"z/web/app')).replace('"', '""') + '"'


@pytest.mark.skipif(not hasattr(__import__("os"), "getuid"), reason="Linux and macOS: the user's own uid")
def test_on_linux_and_macos_the_build_runs_as_this_user(monkeypatch):
    import os

    monkeypatch.setattr(page_build, "rootless", lambda env=None: False)
    assert page_build.user() == f"{os.getuid()}:{os.getgid()}"


@pytest.mark.skipif(not hasattr(__import__("os"), "getuid"), reason="Linux and macOS: rootless Docker")
def test_under_rootless_docker_the_build_runs_as_the_container_s_root_which_is_this_user(monkeypatch):
    monkeypatch.setattr(page_build, "rootless", lambda env=None: True)
    assert page_build.user() == "0:0"


def test_rootless_docker_is_read_from_docker_info(docker):
    docker.set(info='["name=seccomp,profile=builtin","name=rootless","name=cgroupns"]')
    assert page_build.rootless() is True
    docker.set(info='["name=seccomp,profile=builtin","name=cgroupns"]')
    assert page_build.rootless() is False


def test_a_proxy_of_this_window_goes_in_by_its_name_never_its_value(tmp_path, monkeypatch):
    monkeypatch.setattr(page_build, "rootless", lambda env=None: False)
    env = {"HTTPS_PROXY": "http://made-up-proxy.example:3128", "no_proxy": "localhost", "HTTP_PROXY": ""}
    argv = page_build.argv(tmp_path, env)
    named = [argv[i + 1] for i, a in enumerate(argv) if a == "--env"]
    assert "HTTPS_PROXY" in named and "no_proxy" in named and "HTTP_PROXY" not in named
    assert not [a for a in argv if "made-up-proxy" in a]
    bare = page_build.argv(tmp_path, {})
    assert not [bare[i + 1] for i, a in enumerate(bare) if a == "--env" and "PROXY" in bare[i + 1].upper()]


def test_a_build_docker_does_not_finish_in_time_is_removed_by_its_name(tmp_path, monkeypatch):
    from pda.install import record

    monkeypatch.setattr(page_build, "rootless", lambda env=None: False)
    calls = []

    def docker(*args, **kw):
        calls.append(args)
        if args[0] == "run":
            raise record.Unknown("docker run could not run (TimeoutExpired)")
        return None

    monkeypatch.setattr(record, "docker", docker)
    assert "TimeoutExpired" in page_build.build(tmp_path / "web" / "app")
    name = calls[0][calls[0].index("--name") + 1]
    assert name.startswith("ark-page-build-") and calls[1] == ("rm", "-f", name)


def test_the_image_is_one_the_installer_pulls_so_remove_everything_may_take_it():
    assert REF in remove.pulled_refs()
    assert page_build.IMAGE in remove.images_of({})[1]


# --- the start -----------------------------------------------------------------------------------------------------

def test_without_node_the_start_builds_the_page_in_docker_and_records_the_image_it_pulled(clone, docker, capsys):
    _applied(capsys, ALL)
    docker.set(health="demo", page_build_images={REF: {"Id": "sha256:" + "1" * 64}})
    env = agent(capsys, "start")
    assert env["exit"] == 0 and env["ok"], env["findings"]
    (run,) = _runs(docker)
    assert _without_name(run[1:]) == _without_name(page_build.argv(clone.resolve() / "web" / "app", {})[1:])
    up = next(c for c in docker.calls() if c[0] == "compose" and "up" in c)
    assert docker.calls().index(run) < docker.calls().index(up)
    assert (clone / "web" / "app" / "dist").is_dir()
    assert REF in _record_of(clone)["images"]
    said = [line for line in env["stderr"].splitlines() if line.startswith("ark.install start: ")]
    assert said[0] == f"ark.install start: {start.PHASES['page-docker']} ..."
    assert "preflight.node-missing" in codes_of(env)


def test_an_image_that_was_here_before_is_never_the_install_s(clone, docker, capsys):
    _applied(capsys, ALL)
    docker.set(health="demo", images={REF: {"Id": "sha256:" + "2" * 64}})
    assert agent(capsys, "start")["exit"] == 0
    assert len(_runs(docker)) == 1 and REF not in _record_of(clone)["images"]


def test_a_failed_build_in_docker_is_a_warning_and_the_demo_starts_without_the_page(clone, docker, capsys):
    """A proxy, the registry or Docker Hub's limit can stop the build: the demo starts as it did without Node.js."""
    _applied(capsys, ALL)
    docker.set(health="demo", page_build_fails=True)
    env = agent(capsys, "start")
    assert env["exit"] == 0, env["findings"]
    (said,) = [f for f in env["findings"] if f["code"] == "start.page-not-built"]
    assert said["level"] == "warn" and "npm error code E404" in said["message"] and said["fix"]["by"] == "user"
    assert [c for c in docker.calls() if c[0] == "compose" and "up" in c]


def test_with_node_here_the_page_is_built_by_npm_and_no_container_runs(clone, docker, capsys, monkeypatch):
    monkeypatch.setattr(start, "which", lambda name: "npm" if name == "npm" else None)
    ran = []
    monkeypatch.setattr(start, "_run", lambda argv, cwd, timeout: (ran.append(argv), (0, ""))[1])
    _applied(capsys, ALL)
    docker.set(health="demo")
    assert agent(capsys, "start")["exit"] == 0
    assert [a[1] for a in ran] == ["ci", "run"] and _runs(docker) == []


def test_without_the_page_in_the_start_nothing_is_built(clone, docker, capsys):
    _applied(capsys, {**ALL, "machine.assistant": "none", "tour.mock_ai": False, "demo.page": False})
    docker.set(health="demo")
    assert agent(capsys, "start")["exit"] == 0
    assert _runs(docker) == []


def test_the_preflight_says_it_as_information_with_nothing_for_the_user_to_do():
    from pda.install import codes

    code = codes.REGISTRY["preflight.node-missing"]
    assert code.level == "info" and code.fix is None and "built in Docker" in code.template


# --- the demo scripts ----------------------------------------------------------------------------------------------

def test_both_demo_scripts_build_in_docker_when_npm_is_not_here():
    sh = (ROOT / "scripts" / "demo.sh").read_text(encoding="utf-8")
    ps = (ROOT / "scripts" / "demo.ps1").read_text(encoding="utf-8")
    assert '"$py" -m pda.install.page_build || echo' in sh       # a failed build: said, and the demo goes on
    assert "& $py -m pda.install.page_build" in ps and "if ($LASTEXITCODE -ne 0) { Write-Host" in ps


def test_the_module_says_what_failed_in_one_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(page_build, "build", lambda app, env=None: "npm error code E404")
    assert page_build.main(["--root", str(tmp_path)]) == 1
    err = capsys.readouterr().err.splitlines()
    assert err[0] == "page_build: the page's build in Docker failed: npm error code E404"
    assert "goes on without the page" in err[1]


# --- the real build ------------------------------------------------------------------------------------------------

@pytest.mark.docker
def test_the_real_page_is_built_in_the_real_image(tmp_path):
    """The whole build in Docker (the image pulled when absent): web/app copied, without its node_modules, into a
    folder of the test's own, built there, and its dist checked: index.html and the scripts it names."""
    if shutil.which("docker") is None:
        pytest.skip("no docker here")
    app = tmp_path / "web" / "app"
    shutil.copytree(ROOT / "web" / "app", app, ignore=shutil.ignore_patterns("node_modules", "dist"))
    (app / "node_modules").mkdir()
    (app / "node_modules" / "left-by-the-host").write_text("never read", encoding="utf-8")
    assert page_build.build(app) is None
    index = (app / "dist" / "index.html").read_text(encoding="utf-8")
    for src in re.findall(r'src="/([^"]+)"', index):
        assert (app / "dist" / src).is_file(), src
    assert (app / "node_modules" / "left-by-the-host").exists()     # the clone's own node_modules untouched
    assert not (app / "node_modules" / ".package-lock.json").exists()
    done = subprocess.run([sys.executable, "-m", "pda.install.page_build", "--root", str(tmp_path)],
                          capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stderr
