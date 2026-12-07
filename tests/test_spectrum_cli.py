"""Tests for bin/spectrum and the legacy factory-* wrappers. Run: python3 tests/test_spectrum_cli.py"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / "bin"
SPECTRUM = BIN / "spectrum"


def load(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


sp = load("spectrum_cli", SPECTRUM)


def fake_home(tmp: Path) -> Path:
    home = tmp / "home"
    (home / "projects").mkdir(parents=True)
    (home / "projects" / "demo.toml").write_text(
        'id = "demo"\nrepo_path = "%s"\n[gcloud]\nconfig = "demo-cfg"\n' % tmp)
    return home


def run(argv: list[str], home: Path | None = None, stdin: str = "") -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if home is not None:
        env["SPECTRUM_HOME"] = str(home)
    return subprocess.run(argv, input=stdin, capture_output=True, text=True, env=env, timeout=60)


def test_dream_argv_mapping():
    assert sp.dream_argv(["status", "example-project"]) == ["dream-status", "example-project"]
    assert sp.dream_argv(["dream-check", "p", "b", "--json"]) == ["dream-check", "p", "b", "--json"]
    assert sp.dream_argv([]) == ["--help"]
    try:
        sp.dream_argv(["bogus"])
    except SystemExit as exc:
        assert "unknown subcommand" in str(exc)
    else:
        raise AssertionError("bogus subcommand accepted")


def test_every_dream_subcommand_exists_in_factory_dream():
    out = run([str(BIN / "factory-dream"), "--help"]).stdout
    for sub in sp.DREAM_SUBCOMMANDS:
        assert f"dream-{sub}" in out, sub


def test_spectrum_help_and_unknown():
    assert run([str(SPECTRUM), "--help"]).returncode == 0
    res = run([str(SPECTRUM), "nope"])
    assert res.returncode == 2 and "unknown command" in res.stderr


def test_spectrum_dream_help_uses_spectrum_prog():
    res = run([str(SPECTRUM), "dream", "--help"])
    assert res.returncode == 0, res.stderr
    assert "spectrum dream" in res.stdout


def test_spectrum_home_and_projects():
    with tempfile.TemporaryDirectory() as raw:
        home = fake_home(Path(raw))
        assert run([str(SPECTRUM), "home"], home).stdout.strip() == str(home)
        assert run([str(SPECTRUM), "projects"], home).stdout.split() == ["demo"]


def test_env_exports_and_run():
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        home = fake_home(tmp)
        out = run([str(SPECTRUM), "env", "demo", "--exports"], home).stdout
        assert "export CLOUDSDK_ACTIVE_CONFIG_NAME=demo-cfg" in out
        res = run([str(SPECTRUM), "env", "demo", "--", "sh", "-c", 'echo "$FACTORY_PROJECT:$PWD"'], home)
        assert res.returncode == 0, res.stderr
        assert res.stdout.strip() == f"demo:{tmp.resolve()}" or res.stdout.strip() == f"demo:{tmp}"


def test_preflight_wrappers_through_symlink():
    """~/.t3/spectrum/bin/* are symlinks into the repo; wrappers must resolve their real dir."""
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        home = fake_home(tmp)
        link_dir = tmp / "linkbin"
        link_dir.mkdir()
        for name in ("factory-preflight", "factory-git-credential"):
            (link_dir / name).symlink_to(BIN / name)
        res = run([str(link_dir / "factory-preflight"), "--help"], home)
        assert res.returncode == 2 and "demo" in res.stdout, (res.stdout, res.stderr)
        via = run([str(SPECTRUM), "preflight", "--help"], home)
        assert via.returncode == 2 and "demo" in via.stdout


def test_git_credential_is_silent_without_match():
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        home = fake_home(tmp)
        link = tmp / "factory-git-credential"
        link.symlink_to(BIN / "factory-git-credential")
        for argv in ([str(link), "get"], [str(SPECTRUM), "git-credential", "get"], [str(link), "store"]):
            res = subprocess.run(argv, input="protocol=https\nhost=example.invalid\npath=x/y\n\n",
                                 capture_output=True, text=True, timeout=30, cwd=tmp,
                                 env=dict(os.environ, SPECTRUM_HOME=str(home)))
            assert res.returncode == 0 and res.stdout == "", (argv, res.stdout, res.stderr)


def test_dream_instructions_fall_back_to_repo_templates():
    fd = load("factory_dream_tpl", BIN / "factory-dream")
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        saved = fd.SPECTRUM_HOME
        fd.SPECTRUM_HOME = tmp / "home"
        try:
            path, label = fd.resolve_instructions({"id": "example-project"}, tmp / "corpus")
            assert path == BIN.parent / "templates" / "dream-instructions.example-project.md", label
            path, label = fd.resolve_instructions({"id": "no-template"}, tmp / "corpus")
            assert path is None and label == "builtin"
        finally:
            fd.SPECTRUM_HOME = saved


def main() -> int:
    tests = [(name, obj) for name, obj in sorted(globals().items()) if name.startswith("test_") and callable(obj)]
    failed = 0
    for name, test in tests:
        try:
            test()
        except Exception:  # noqa: BLE001
            failed += 1
            print(f"FAIL {name}")
            traceback.print_exc()
        else:
            print(f"ok   {name}")
    print(f"\n{len(tests) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
