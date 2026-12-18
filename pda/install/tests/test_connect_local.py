"""`connect.local: stdio` (docs/designs/install.md, section 4.4; Part 7.1, DR-234 to DR-236), against a stand-in Docker:
the line the engine gives for the user's own client, SP-1's, and what it holds to. Nothing is started, no client's
settings exist here, and `claude` is never run: the tests read the printed line alone.

The local entry must reach only this install's `ark-demo` (the tie), run as the caller `desktop` with its levels, hand the
client no token or secret, and refuse a gateway not serving the made-up life (here at the engine; at the entry
itself, `gateway/tests/test_stdio_demo_only.py`). INS-21's ack holds for it as Part 6 bound it (DR-232)."""

from __future__ import annotations

import json
import os
import shlex
from pathlib import Path

import pytest
import yaml

from pda import settings
from pda.install import connect, engine, record
from pda.install.__main__ import ack_of
from pda.install import manifest
from pda.install.manifest import BY_ID
from pda.install.tests.conftest import ALL, ack, agent, codes_of

FILES = ("deploy/compose.yaml", "deploy/compose.connector.yaml", "deploy/compose.assistant.yaml",
         "assistant/tests/standin.compose.yaml", "deploy/compose.page-demo.yaml", "deploy/compose.connector-dev.yaml")
ENTRY = ["exec", "-T", "gateway", "python", "-m", "gateway", "stdio", "--caller", "desktop", "--demo-only"]
READS = {"compose ls", "volume ls", "volume inspect"}


def _pairs(answers: dict) -> list[str]:
    return [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in answers.items()]


def _running(clone: Path, docker, health="demo", with_record: bool = True) -> None:
    """This install's ark-demo running, as compose lists it after a start, its gateway's health as given."""
    if with_record:
        record.write(clone, record.new(clone))
    docker.set(projects=[{"Name": "ark-demo", "Status": "running(6)",
                          "ConfigFiles": ",".join(str((clone / f).resolve()) for f in FILES)}],
               ps=[{"Service": s, "State": "running", "Health": "", "Publishers": []}
                   for s in ("gateway", "connector", "sources", "page", "assistant", "assistant-ask")],
               health=health)


def _on(capsys) -> dict:
    return agent(capsys, "answer", "connect.local=stdio", "--ack", ack(capsys, "connect.local"))


def _execs(docker) -> list[list[str]]:
    return [c for c in docker.calls() if c[0] == "compose" and "exec" in c]


# --- the line: SP-1's, on both systems --------------------------------------------------------------------------------

def test_the_line_is_sp1s_on_linux():
    setup = connect.client("/srv/demo/personal-data-ark", windows=False)
    assert setup["command"] == "docker"
    assert setup["args"] == ["compose", "-p", "ark-demo", "-f", "/srv/demo/personal-data-ark/deploy/compose.yaml", *ENTRY]
    assert setup["add"] == ("claude mcp add --transport stdio --scope local ark -- docker compose -p ark-demo -f "
                            "/srv/demo/personal-data-ark/deploy/compose.yaml exec -T gateway python -m gateway stdio "
                            "--caller desktop --demo-only")
    assert setup["remove"] == "claude mcp remove --scope local ark"
    assert (setup["name"], setup["scope"], setup["caller"], setup["by"]) == ("ark", "local", "desktop", "user")
    assert setup["folder"] == "/srv/demo/personal-data-ark"


def test_the_line_is_sp1s_on_windows_with_backslashes_and_no_cmd_wrapper():
    setup = connect.client(r"C:\demo\personal-data-ark", windows=True)
    assert setup["args"][4] == r"C:\demo\personal-data-ark\deploy\compose.yaml"
    assert setup["add"] == (r"claude mcp add --transport stdio --scope local ark '--' docker compose -p ark-demo -f "
                            r"C:\demo\personal-data-ark\deploy\compose.yaml exec -T gateway python -m gateway "
                            r"stdio --caller desktop --demo-only")
    assert "cmd" not in setup["args"] and "/c" not in setup["args"]
    assert setup["shell"] == "PowerShell", "the line says which shell it is for"
    assert setup["git_bash"] == ("claude mcp add --transport stdio --scope local ark -- docker compose -p ark-demo -f "
                                 "C:/demo/personal-data-ark/deploy/compose.yaml exec -T gateway python -m gateway "
                                 "stdio --caller desktop --demo-only")


def test_a_folder_with_a_space_is_quoted_for_the_users_own_shell():
    posix = connect.client("/srv/demo folder/ark", windows=False)
    assert "'/srv/demo folder/ark/deploy/compose.yaml'" in posix["add"]
    assert shlex.split(posix["add"]) == ["claude", "mcp", "add", "--transport", "stdio", "--scope", "local", "ark",
                                         "--", "docker", *posix["args"]]
    windows = connect.client(r"C:\Demo Folder\ark", windows=True)
    assert r"'C:\Demo Folder\ark\deploy\compose.yaml'" in windows["add"], "single quotes: literal in PowerShell"
    assert "'C:/Demo Folder/ark/deploy/compose.yaml'" in windows["git_bash"]
    assert shlex.split(windows["git_bash"])[14] == "C:/Demo Folder/ark/deploy/compose.yaml"


def test_the_line_names_the_install_records_project_and_this_clones_compose_file_alone(tmp_path):
    """The project is the install record's own (`ark-demo`), and the one file is this clone's deploy/compose.yaml: a file
    the tie counts as this install's (record.FILE_FOLDERS). `exec` needs it alone (SP-1). What it reaches once the
    client runs it is held at the entry and at the gateway's listener (`--demo-only`, `demo_only`: DR-253), in
    gateway/tests/test_stdio_demo_only.py."""
    setup = connect.client(tmp_path)
    args = setup["args"]
    assert args[:3] == ["compose", "-p", record.PROJECT] and args.count("-f") == 1 and args.count("-p") == 1
    assert record._ours_file(args[4], tmp_path) and Path(args[4]) == tmp_path / "deploy" / "compose.yaml"
    assert "ark-test" not in json.dumps(setup)


def test_the_entry_runs_as_desktop_a_local_caller_with_its_levels(clone, capsys):
    """`--caller desktop`, once; the settings the engine renders keep `desktop` a local caller with the example's levels
    (summary everywhere, beyond ask): its own levels on the Domains page, every call in the Log as `desktop`."""
    args = connect.client(clone)["args"]
    assert args[args.index("--caller") + 1] == "desktop" and args.count("--caller") == 1
    loaded = engine.check({**ALL, "connect.local": "stdio"})        # the settings the answers make, validated
    example = yaml.safe_load(Path(settings.__file__).resolve().parents[1].joinpath("settings.example.yaml")
                             .read_text(encoding="utf-8"))
    assert loaded.get("callers.desktop.kind") == "local" and "desktop" in loaded.data["callers"]
    assert loaded.data["callers"]["desktop"] == example["callers"]["desktop"]


def test_the_client_is_handed_no_token_and_no_secret(clone):
    """No token, no token file, no address of the listener, no environment variable: the entry reads its token inside
    the container, from the gateway's tmpfs, and the client is handed the protocol's answers alone."""
    setup = connect.client(clone)
    text = json.dumps(setup).lower()
    for word in ("token", "--api", "--env", "secret", "pda_", "bearer", "7410", "authkey", "password"):
        assert word not in text, word
    assert "-e" not in setup["args"] and "-e" not in shlex.split(setup["add"], posix=False)


# --- INS-21: the line comes only after the explanation's ack ----------------------------------------------------------

def test_ins21_no_line_without_the_ack_explain_handed_out(clone, docker, capsys):
    _running(clone, docker)
    q = BY_ID["connect.local"]
    for given in ([], ["--ack", ack_of(q, "")], ["--ack", "0" * 16]):
        env = agent(capsys, "answer", "connect.local=stdio", *given)
        assert env["exit"] == 2 and codes_of(env) == ["refused.needs-ack"] and "client" not in env["data"]
        assert env["user_steps"] == []
    assert _execs(docker) == [], "nothing is asked of the gateway before the ack"
    assert "connect.local" not in engine.read_draft(engine.Clone(clone)).answers


# --- the engine gives the line: answer, and start -----------------------------------------------------------------------

def test_answer_gives_the_line_for_this_installs_running_demo_beside_a_demo_gateway(clone, docker, capsys):
    _running(clone, docker)
    env = _on(capsys)
    assert env["exit"] == 0 and env["ok"], env["findings"]
    setup = connect.client(clone)
    assert env["data"]["client"] == setup
    assert "connect.local-line" in codes_of(env)
    line = next(f for f in env["findings"] if f["code"] == "connect.local-line")
    assert line["fix"] == {"by": "user", "run": setup["add"]} and str(clone) in line["message"]
    desktop = next(f for f in env["findings"] if f["code"] == "connect.local-desktop")
    assert env["user_steps"] == [{"say": f"{line['message']}: {setup['add']}", "run": setup["add"]},
                                 {"say": f"{desktop['message']}: {desktop['fix']['say']}"}]
    assert engine.read_draft(engine.Clone(clone)).answers["connect.local"] == "stdio"
    (health,) = _execs(docker)
    assert health[-6:] == ["-T", "gateway", "python", "-m", "gateway", "health"]
    assert docker.kinds() <= READS | {"compose exec"}, "reads alone: the tie and the health; nothing started"


def test_answer_before_the_demo_runs_keeps_it_and_says_start_gives_the_line(clone, docker, capsys):
    env = _on(capsys)
    assert env["exit"] == 0 and codes_of(env) == ["connect.local-after-start"] and env["data"]["client"] is None
    assert env["user_steps"] == [] and docker.kinds() <= READS
    assert engine.read_draft(engine.Clone(clone)).answers["connect.local"] == "stdio"


def test_start_gives_the_line_after_the_health_says_demo(clone, docker, capsys):
    assert agent(capsys, "answer", *_pairs({**ALL, "connect.local": "stdio"}), "--ack",
                 ack(capsys, "connect.local"))["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0
    docker.set(health="demo", up_volumes=["ark-demo_store-data"])
    env = agent(capsys, "start")
    assert env["exit"] == 0, env["findings"]
    assert env["data"]["client"] == connect.client(clone) and "connect.local-line" in codes_of(env)
    ups = [c for c in docker.calls() if c[0] == "compose" and "up" in c]
    (up,) = ups
    assert up[up.index("600") + 1:] == ["gateway", "connector", "sources", "page", "assistant", "assistant-ask"], \
        "nothing more is started for the local entry"
    calls = docker.calls()
    assert calls.index(next(c for c in calls if "health" in c)) > calls.index(up)


def test_start_without_the_option_gives_no_line(clone, docker, capsys):
    assert agent(capsys, "answer", *_pairs(ALL))["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0
    docker.set(health="demo", up_volumes=["ark-demo_store-data"])
    env = agent(capsys, "start")
    assert env["exit"] == 0 and env["data"]["client"] is None and "connect.local-line" not in codes_of(env)


# --- refused: not this install's ark-demo, or a gateway not on the made-up life ----------------------------------------------

def test_a_pda_that_is_not_this_installs_is_refused_and_nothing_is_kept(clone, docker, capsys):
    _running(clone, docker, with_record=False)
    env = _on(capsys)
    assert env["exit"] == 2 and codes_of(env) == ["install.not-ours"] and "client" not in env["data"]
    assert "connect.local" not in engine.read_draft(engine.Clone(clone)).answers
    assert docker.kinds() <= READS and _execs(docker) == []


def test_a_pda_listed_from_another_clone_is_refused(clone, docker, capsys, tmp_path):
    record.write(clone, record.new(clone))
    other = tmp_path / "other"
    docker.set(projects=[{"Name": "ark-demo", "Status": "running(6)",
                          "ConfigFiles": ",".join(str((other / f).resolve()) for f in FILES)}], health="demo")
    env = _on(capsys)
    assert env["exit"] == 2 and codes_of(env) == ["install.not-ours"] and _execs(docker) == []


def test_docker_that_cannot_be_asked_is_a_refusal(clone, capsys, monkeypatch):
    monkeypatch.delenv("PDA_INSTALL_DOCKER")
    env = _on(capsys)
    assert env["exit"] == 2 and codes_of(env) == ["install.unknown"]
    assert "connect.local" not in engine.read_draft(engine.Clone(clone)).answers


@pytest.mark.parametrize("health", ["own", "unmarked", None])
def test_a_gateway_not_serving_the_made_up_life_is_refused_and_no_line_given(health, clone, docker, capsys):
    _running(clone, docker, health=health)
    env = _on(capsys)
    assert env["exit"] == 2 and codes_of(env) == ["demo.health"] and "client" not in env["data"]
    assert "nothing was kept" in env["findings"][0]["message"]
    assert "connect.local" not in engine.read_draft(engine.Clone(clone)).answers
    assert not [c for c in docker.calls() if c[0] == "compose" and ("up" in c or "down" in c)], "nothing changed"


def test_settings_or_a_store_not_on_the_made_up_life_refuse_before_docker(clone, docker, capsys, monkeypatch):
    _running(clone, docker)
    monkeypatch.setenv("PDA_STORE_OWN_DATA", "1")
    env = _on(capsys)
    assert env["exit"] == 2 and codes_of(env) == ["demo.store-own"] and _execs(docker) == []


def test_start_beside_a_gateway_that_is_not_demo_gives_no_line(clone, docker, capsys):
    assert agent(capsys, "answer", *_pairs({**ALL, "connect.local": "stdio"}), "--ack",
                 ack(capsys, "connect.local"))["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0
    docker.set(health="own", up_volumes=["ark-demo_store-data"])
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "demo.health"
    assert "client" not in env["data"] and "connect.local-line" not in codes_of(env)


# --- connect --off local ----------------------------------------------------------------------------------------------

def test_connect_off_local_sets_none_names_the_users_removal_and_runs_nothing(clone, docker, capsys):
    _on(capsys)
    env = agent(capsys, "connect", "--off", "local")
    assert env["exit"] == 0 and codes_of(env) == ["connect.local-off", "connect.local-remove"], env["findings"]
    draft = engine.read_draft(engine.Clone(clone))
    assert draft.answers["connect.local"] == "none" and "connect.local" not in draft.explained
    remove = next(f for f in env["findings"] if f["code"] == "connect.local-remove")
    assert remove["fix"] == {"by": "user", "run": "claude mcp remove --scope local ark"}
    assert env["user_steps"] == [{"say": f"{remove['message']}: claude mcp remove --scope local ark",
                                  "run": "claude mcp remove --scope local ark"}]
    assert env["data"]["stopped"] == [] and env["data"]["cleared"] == ["connect.local"]
    assert docker.kinds() <= READS, "nothing ran for the option: nothing is stopped"
    assert not [c for c in docker.calls() if c[0] == "compose" and c[1] != "ls"]


def test_on_again_after_off_needs_its_explanation_again(clone, docker, capsys):
    first = ack(capsys, "connect.local")
    assert agent(capsys, "answer", "connect.local=stdio", "--ack", first)["exit"] == 0
    assert agent(capsys, "connect", "--off", "local")["exit"] == 0
    env = agent(capsys, "answer", "connect.local=stdio", "--ack", first)
    assert env["exit"] == 2 and codes_of(env) == ["refused.needs-ack"]
    assert "run explain first" in env["findings"][0]["message"]
    assert _on(capsys)["exit"] == 0


def test_connect_off_local_when_it_was_not_on_writes_nothing(clone, docker, capsys):
    assert agent(capsys, "answer", *_pairs(ALL))["exit"] == 0
    before = (clone / "build" / "install" / "draft.yaml").read_bytes()
    env = agent(capsys, "connect", "--off", "local")
    assert env["exit"] == 0 and codes_of(env) == ["connect.local-off", "connect.local-remove"]
    assert "was not on" in env["findings"][0]["message"] and env["data"]["cleared"] == []
    assert (clone / "build" / "install" / "draft.yaml").read_bytes() == before
    assert docker.calls() == []


def test_the_engine_never_runs_claude(clone, docker, capsys, monkeypatch):
    """The line is printed, never run: nothing the engine starts or looks up names `claude` through a whole run
    (`subprocess.run` and `Popen`, `os.system`, `os.startfile`, `shutil.which`, wherever a module of the engine
    holds them)."""
    import os
    import shutil
    import subprocess
    import sys

    ran: list[list[str]] = []
    real_run, real_popen, real_which = subprocess.run, subprocess.Popen, shutil.which

    def _argv(argv) -> list[str]:
        return [str(x) for x in argv] if isinstance(argv, (list, tuple)) else [str(argv)]

    def run(argv, *a, **k):
        ran.append(_argv(argv))
        return real_run(argv, *a, **k)

    def popen(argv, *a, **k):
        ran.append(_argv(argv))
        return real_popen(argv, *a, **k)

    def system(command):
        ran.append(_argv(command))
        return 0

    def startfile(path, *a, **k):
        ran.append([str(path)])

    def which(name, *a, **k):
        ran.append([str(name)])
        return real_which(name, *a, **k)

    fakes = {id(subprocess.run): run, id(subprocess.Popen): popen, id(os.system): system, id(shutil.which): which}
    if hasattr(os, "startfile"):
        fakes[id(os.startfile)] = startfile
    for name, module in list(sys.modules.items()):     # the module's own name, and any the engine imported itself
        if module is not None and (name in ("subprocess", "os", "shutil") or name.startswith("pda.")):
            for attr, value in list(vars(module).items()):
                if id(value) in fakes:
                    monkeypatch.setattr(module, attr, fakes[id(value)])
    monkeypatch.setattr(os, "startfile", startfile, raising=False)
    _running(clone, docker)
    _on(capsys)
    agent(capsys, "answer", "connect.local=none")
    _on(capsys)
    agent(capsys, "connect", "--off", "local")
    assert ran, "the stand-in Docker was run: the watch saw the engine's processes"
    named = [a for a in ran if any(Path(x).stem.lower() == "claude" for part in a for x in part.split())]
    assert not named, named


def test_the_watch_would_see_claude_by_each_door(monkeypatch):
    """The watch above is not blind: each door it watches, called with `claude`, is seen."""
    import os
    import shutil
    import subprocess

    seen = []
    monkeypatch.setattr(subprocess, "Popen", lambda argv, *a, **k: seen.append(argv))
    monkeypatch.setattr(os, "system", lambda c: seen.append(c))
    monkeypatch.setattr(os, "startfile", lambda p, *a, **k: seen.append(p), raising=False)
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: seen.append(n))
    subprocess.Popen(["claude", "mcp", "list"])
    os.system("claude mcp list")
    os.startfile("claude")
    shutil.which("claude")
    assert len(seen) == 4 and all("claude" in str(s) for s in seen)


# --- the clone's path: one safe set, and the line as PowerShell parses it (DR-250 to DR-252) ---------------------------

SAFE = r"C:\demo\personal-data-ark"
SPACE = r"C:\Demo Folder\ark"
REFUSED = {
    "dollar": r"C:\demo\a$(Write-Host PWNED)b\Ark",
    "variable": r"C:\x\$env:USERNAME\Ark",
    "backtick": "C:\\x\\a`nb`$(Write-Host PWNED)\\Ark",
    "double quote": 'C:\\x\\a";Write-Host PWNED;#\\Ark',
    "curly double quote": "C:\\x\\a\u201d;Write-Host PWNED2;#Ark",
    "curly single quote": "C:\\x\\a\u2019;Write-Host PWNED3;#\u2018\\Ark",
    "percent": r"C:\x\%USERPROFILE%\Ark",
    "semicolon": r"C:\x\a;Write-Host PWNED\Ark",
    "ampersand": r"C:\x\a&Write-Host PWNED\Ark",
    "pipe": r"C:\x\a|Write-Host PWNED\Ark",
    "open bracket": r"C:\x\a(Write-Host PWNED\Ark",
    "close bracket": r"C:\x\a)Write-Host PWNED\Ark",
    "single quote": r"C:\x\a';Write-Host PWNED;'\Ark",
    "newline": "C:\\x\\a\nWrite-Host PWNED\\Ark",
    "non-ASCII": "C:\\demo\\Caf\u00e9\\Ark",
}

_PARSE = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$lines = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($env:PDA_PARSE_LINES)) | ConvertFrom-Json
$out = @()
foreach ($line in $lines) {
    $tokens = $null; $errors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseInput($line, [ref]$tokens, [ref]$errors)
    $commands = @($ast.FindAll({ $args[0] -is [System.Management.Automation.Language.CommandAst] }, $true))
    $inner = @($ast.FindAll({ $n = $args[0]
        $n -is [System.Management.Automation.Language.SubExpressionAst] -or
        $n -is [System.Management.Automation.Language.ExpandableStringExpressionAst] -or
        $n -is [System.Management.Automation.Language.VariableExpressionAst] -or
        $n -is [System.Management.Automation.Language.ParenExpressionAst] -or
        $n -is [System.Management.Automation.Language.ScriptBlockExpressionAst] }, $true))
    $elements = @()
    if ($commands.Count -eq 1) {
        foreach ($e in $commands[0].CommandElements) {
            if ($e -is [System.Management.Automation.Language.StringConstantExpressionAst]) { $elements += $e.Value }
            elseif ($e -is [System.Management.Automation.Language.CommandParameterAst]) { $elements += $e.Extent.Text }
            else { $elements += '<' + $e.GetType().Name + '>' }
        }
    }
    $out += [pscustomobject]@{ errors = @($errors).Count; statements = $ast.EndBlock.Statements.Count;
                               commands = $commands.Count; inner = $inner.Count; elements = $elements }
}
ConvertTo-Json -InputObject @($out) -Depth 4 -Compress
"""


def _powershells() -> list[str]:
    import shutil

    return [p for p in (shutil.which("pwsh"), shutil.which("powershell.exe") or shutil.which("powershell")) if p]


def _parse(shell: str, lines: list[str]) -> list[dict]:
    """Each line as PowerShell's own parser reads it, never run: the lines go in as data (base64 JSON in a variable of
    the child's environment), and the script only calls `Parser::ParseInput` on each."""
    import base64
    import os
    import subprocess

    encoded = base64.b64encode(_PARSE.encode("utf-16-le")).decode("ascii")
    data = base64.b64encode(json.dumps(lines).encode("utf-8")).decode("ascii")
    done = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],  # nosec B603
                          capture_output=True, timeout=120, env={**os.environ, "PDA_PARSE_LINES": data})
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    return json.loads(done.stdout.decode("utf-8"))


@pytest.fixture(params=_powershells() or [None], ids=lambda p: Path(p).stem if p else "none")
def powershell(request):
    if request.param is None:
        pytest.skip("neither pwsh nor powershell.exe is on this computer: the line's parse is checked where one is")
    return request.param


def _one_command(parsed: dict, argv: list[str]) -> None:
    assert parsed["errors"] == 0 and parsed["statements"] == 1 and parsed["commands"] == 1, parsed
    assert parsed["inner"] == 0, "no subexpression, variable or expandable string"
    assert parsed["elements"] == argv, "each argument reaches the command as itself"


def test_powershell_reads_the_line_as_one_command_with_its_arguments_as_given(powershell):
    lines, argvs = [], []
    for root in (SAFE, SPACE):
        lines.append(connect.client(root, windows=True)["add"])
        argvs.append(connect.argv(root, True))
    for parsed, argv in zip(_parse(powershell, lines), argvs):
        _one_command(parsed, argv)
        assert "--" in parsed["elements"], "the quoted `--` is an argument, never the end of parameters (DR-251)"


def test_each_refused_character_class_gives_no_line_and_its_quoting_alone_would_hold(powershell):
    """A path beyond the safe set gets no line (DR-250). Behind it, the quoting by itself still gives PowerShell one
    command with no subexpression for each refused class: single quotes, each of PowerShell's single quotes doubled."""
    for why, root in REFUSED.items():
        with pytest.raises(engine.Refusal) as refused:
            connect.client(root, windows=True)
        assert refused.value.code == "connect.local-path" and refused.value.exit == 2, why
    argvs = [connect.argv(root, True) for root in REFUSED.values()]
    lines = [" ".join(connect.powershell(a) for a in argv) for argv in argvs]
    for why, parsed, argv in zip(REFUSED, _parse(powershell, lines), argvs):
        assert parsed["errors"] == 0 and parsed["commands"] == 1 and parsed["inner"] == 0, (why, parsed)
        assert parsed["elements"] == argv, why


@pytest.mark.parametrize("why", sorted(REFUSED))
def test_a_refused_path_is_refused_on_linux_too(why):
    root = "/srv/" + REFUSED[why].split("\\", 2)[-1].replace("\\", "/")
    with pytest.raises(engine.Refusal) as refused:
        connect.client(root, windows=False)
    assert refused.value.code == "connect.local-path"


def test_the_safe_set_is_letters_digits_space_and_the_paths_marks():
    assert connect.path_safe(r"C:\a-b_c.d\E 9/f:g")
    for ch in "$`\"'%;&|()\n\t*?<>!#@^~+=,[]{}\u00e9\u201c\u201d\u2018\u2019":
        assert not connect.path_safe(f"C:\\a{ch}b"), repr(ch)


def _at(root: Path, monkeypatch) -> Path:
    from pda.install import __main__ as main

    (root / "deploy").mkdir(parents=True)
    monkeypatch.setattr(main, "ROOT", root)
    engine.write_draft(engine.Clone(root), engine.Draft(manifest.MANIFEST_VERSION, {}, None, orientation_done=True))
    return root


def test_answer_in_a_clone_whose_path_is_refused_keeps_nothing_and_asks_docker_nothing(clone, docker, capsys,
                                                                                      monkeypatch, tmp_path):
    other = _at(tmp_path / "Caf\u00e9 $(x) clone", monkeypatch)
    _running(other, docker)
    env = _on(capsys)
    assert env["exit"] == 2 and codes_of(env) == ["connect.local-path"] and "client" not in env["data"]
    finding = env["findings"][0]
    assert "nothing was kept" in finding["message"] and str(other) not in finding["message"], "the problem, not the path"
    assert "plain folder" in finding["fix"]["say"]
    assert "connect.local" not in engine.read_draft(engine.Clone(other)).answers
    assert docker.calls() == []


def test_start_in_a_clone_whose_path_is_refused_starts_nothing(clone, docker, capsys, monkeypatch):
    assert agent(capsys, "answer", *_pairs({**ALL, "connect.local": "stdio"}), "--ack",
                 ack(capsys, "connect.local"))["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0
    docker.set(health="demo", up_volumes=["ark-demo_store-data"])
    monkeypatch.setattr(connect, "path_safe", lambda root: False)
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "connect.local-path", env["findings"]
    assert "nothing was started or changed" in env["findings"][-1]["message"]
    assert not [c for c in docker.calls() if c[0] == "compose" and ("up" in c or "down" in c)]


def test_connect_off_local_names_the_removal_whatever_the_path_holds(clone, docker, capsys, monkeypatch, tmp_path):
    _at(tmp_path / "a$b", monkeypatch)
    env = agent(capsys, "connect", "--off", "local")
    assert env["exit"] == 0 and codes_of(env) == ["connect.local-off", "connect.local-remove"]
    assert "add" not in env["data"]["client"], "no line is given here, only the removal"


def test_the_finding_says_the_shell_and_on_windows_gives_the_git_bash_form(clone, docker, capsys):
    _running(clone, docker)
    env = _on(capsys)
    setup = connect.client(clone)
    line = next(f for f in env["findings"] if f["code"] == "connect.local-line")
    assert f"in {setup['shell']}, in a terminal" in line["message"]
    if setup["git_bash"]:
        assert f"in Git Bash, this form instead: {setup['git_bash']}" in line["message"]
        assert "\\" not in setup["git_bash"]
    else:
        assert setup["shell"] == "sh" and "Git Bash" not in line["message"]


def test_answer_none_after_stdio_names_the_same_removal_as_connect_off(clone, docker, capsys):
    _running(clone, docker)
    assert _on(capsys)["exit"] == 0
    env = agent(capsys, "answer", "connect.local=none")
    assert env["exit"] == 0 and "connect.local-remove" in codes_of(env), env["findings"]
    remove = next(f for f in env["findings"] if f["code"] == "connect.local-remove")
    assert remove["fix"] == {"by": "user", "run": "claude mcp remove --scope local ark"}
    assert {"say": f"{remove['message']}: claude mcp remove --scope local ark",
            "run": "claude mcp remove --scope local ark"} in env["user_steps"]
    off = agent(capsys, "connect", "--off", "local")
    assert next(f for f in off["findings"] if f["code"] == "connect.local-remove") == remove
    again = agent(capsys, "answer", "connect.local=none")
    assert "connect.local-remove" not in codes_of(again), "named once, when it goes from stdio to none"


# --- without `claude`, and Claude Desktop's route (DR-320) -------------------------------------------------------------
# The demo's first install: Claude Code ran inside the Claude desktop app, which puts no `claude` on the PATH, so the
# line could not run; the user connected Claude Desktop instead, with no words from the installer for it.

def test_without_claude_on_the_path_both_routes_are_given_and_the_line_says_so(clone, docker, capsys, monkeypatch):
    from pda.install import start
    monkeypatch.setattr(start, "which", lambda name: None)
    _running(clone, docker)
    env = _on(capsys)
    assert env["exit"] == 0 and env["ok"], env["findings"]
    assert [c for c in codes_of(env) if c.startswith("connect.local-")] == [
        "connect.local-no-claude", "connect.local-line", "connect.local-desktop"]
    warn = next(f for f in env["findings"] if f["code"] == "connect.local-no-claude")
    assert warn["level"] == "warn" and warn["fix"]["by"] == "user" and "Claude Desktop route" in warn["fix"]["say"]
    assert env["data"]["client"]["claude"] is False


def test_with_claude_on_the_path_the_line_comes_without_the_warning(clone, docker, capsys, monkeypatch):
    from pda.install import start
    monkeypatch.setattr(start, "which", lambda name: f"/usr/local/bin/{name}" if name == "claude" else None)
    _running(clone, docker)
    env = _on(capsys)
    assert "connect.local-no-claude" not in codes_of(env)
    assert {"connect.local-line", "connect.local-desktop"} <= set(codes_of(env))
    assert env["data"]["client"]["claude"] is True


def test_the_desktop_entry_is_the_lines_own_command_ready_to_merge(clone, docker, capsys, monkeypatch):
    """One `mcpServers` key holding the `ark` entry: the same arguments as the line, never a token or a secret; the
    words say where it goes (top level, or inside an `mcpServers` already there) and point to the app's settings
    page, not to a fixed path."""
    from pda.install import start
    monkeypatch.setattr(start, "which", lambda name: None)
    _running(clone, docker)
    env = _on(capsys)
    setup = env["data"]["client"]
    finding = next(f for f in env["findings"] if f["code"] == "connect.local-desktop")
    entry = json.loads(finding["fix"]["say"])
    assert entry == setup["desktop"] == {"mcpServers": {"ark": {"command": entry["mcpServers"]["ark"]["command"],
                                                                "args": setup["args"]}}}
    assert entry["mcpServers"]["ark"]["args"][:4] == ["compose", "-p", "ark-demo", "-f"]
    assert entry["mcpServers"]["ark"]["args"][5:] == ENTRY
    assert entry["mcpServers"]["ark"]["args"][4] == str(Path(clone).resolve() / "deploy" / "compose.yaml")
    words = finding["message"]
    assert "top level" in words and "add only the ark entry inside it" in words
    assert "Local MCP servers" in words and "Edit config" in words and "claude_desktop_config.json" not in words
    assert "never" in words and finding["fix"]["by"] == "user"
    assert "token" not in json.dumps(entry).lower() and "secret" not in json.dumps(entry).lower()


@pytest.mark.parametrize("found,copy,expected", [
    ("/usr/bin/docker", None, str(Path("/usr/bin/docker").resolve())),       # on the PATH: its full path
    (None, "machine", connect.DESKTOP_DOCKER),                               # Windows, not on PATH: Desktop's copy
    pytest.param(None, "user", "per-user", id="per-user-copy",               # or a per-user install's copy
                 marks=pytest.mark.skipif(os.name != "nt", reason="%LOCALAPPDATA% is expanded on Windows alone")),
    (None, None, "docker"),                                                  # neither: the bare name
], ids=["on-the-path", "docker-desktops-copy", "per-user-copy", "neither"])
def test_the_desktop_entry_names_docker_by_its_full_path_where_one_is_found(monkeypatch, tmp_path, found, copy,
                                                                            expected):
    from pda.install import start
    monkeypatch.setattr(start, "which", lambda name: found if name == "docker" else None)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    user = tmp_path / "Programs" / "DockerDesktop" / "resources" / "bin" / "docker.exe"
    if copy == "user":
        user.parent.mkdir(parents=True)
        user.write_bytes(b"")
    real = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: copy == "machine" if str(self) == connect.DESKTOP_DOCKER
                        else real(self))
    assert connect.docker_path(windows=True) == (str(user) if expected == "per-user" else expected)


def test_a_foreign_platforms_setup_probes_nothing_of_this_computer():
    """A line worked out for another system (the tests' fixed paths) names `docker` plainly and says nothing of
    `claude`: only this computer's own clone is probed."""
    setup = connect.client(r"C:\demo\personal-data-ark", windows=True)
    assert setup["claude"] is None and setup["desktop"]["mcpServers"]["ark"]["command"] == "docker"
    assert setup["desktop"]["mcpServers"]["ark"]["args"][4] == r"C:\demo\personal-data-ark\deploy\compose.yaml"


def test_the_removal_names_claude_desktops_entry_too(clone, docker, capsys):
    _on(capsys)
    env = agent(capsys, "connect", "--off", "local")
    remove = next(f for f in env["findings"] if f["code"] == "connect.local-remove")
    assert "for Claude Desktop" in remove["message"] and "delete the ark entry" in remove["message"]
    assert "restart the app" in remove["message"] and "Local MCP servers" in remove["message"]
