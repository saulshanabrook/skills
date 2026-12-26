import json
import sys
from pathlib import Path

import pytest

from plannotator_workstreams import workspace

TOOLS = ("codex", "claude", "agy", "plannotator")


def script(path: Path, body: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\necho "$0 $*" >> "$LOG"\n' + body)
    path.chmod(0o755)


@pytest.fixture
def binaries(tmp_path, monkeypatch):
    directory = tmp_path / "active bin"
    for name, version in zip(
        TOOLS, ("codex-cli 0.180.0", "2.1.358 (Claude Code)", "1.6.4", "plannotator 0.29.54"), strict=True
    ):
        script(
            directory / name,
            f'''
case "$1" in
    --version) echo "{version}" ;;
    update) echo "native {name} update" ;;
    *) exit 2 ;;
esac
''',
        )
    monkeypatch.setenv("LOG", str(tmp_path / "log"))
    monkeypatch.setenv("PATH", f"{directory}:{tmp_path}/bin")
    monkeypatch.setattr(sys, "argv", ["workstream", "update"])
    return directory


@pytest.mark.parametrize("dry_run", [True, False])
def test_path_first_and_warning_before_dispatch(binaries, tmp_path, capfd, dry_run):
    wrapper = tmp_path / "Caskroom/antigravity-cli/1.6.4,123/.homebrew-command-wrappers/agy"
    script(wrapper, "exit 13")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/agy").symlink_to(wrapper)
    standalone = tmp_path / "standalone"
    (binaries / "agy").rename(standalone)
    (binaries / "agy").symlink_to(standalone)
    if dry_run:
        sys.argv.append("--dry-run")
    workspace.main()
    out, err = capfd.readouterr()
    assert not err
    arguments = ["--version"] if dry_run else ["--version", "update", "--version"]
    assert (tmp_path / "log").read_text().splitlines() == [
        f"{binaries / name} {arg}" for name in TOOLS for arg in arguments
    ]
    warning = "codex update may restart Codex's shared server and interrupt active or queued work"
    assert out.index(warning) < out.index(str(binaries / "codex"))
    assert "workstream pause" in out and "resume may need a few minutes" in out and "Inbox keeps running" in out
    if dry_run:
        assert out.count("would run") == 4
    else:
        assert out.index(warning) < out.index("native codex update")
        assert out.count("unchanged") == 4


def test_nonzero_after_install_preserves_diagnostics_and_continues(binaries, capfd):
    script(
        binaries / "codex",
        """
case "$1" in
    --version) if test -f "$0.new"; then echo "codex-cli 0.100.0"; else echo "codex-cli 0.99.0"; fi ;;
    update) echo upgraded > "$0.new"; echo "server restart failed" >&2; exit 42 ;;
esac
""",
    )
    with pytest.raises(SystemExit, match="^1$"):
        workspace.main()
    out, err = capfd.readouterr()
    assert "server restart failed" in err and "42" in err
    assert "codex upgraded: 0.99.0 → 0.100.0" in out
    assert "plannotator unchanged" in out and "Restart panes manually" in out


@pytest.mark.parametrize(
    ("token", "error"),
    [
        ("claude-code", None),
        ("claude-code@latest", None),
        ("claude-code@beta", "unrecognized Caskroom"),
        ("claude-code-copy", "unrecognized Caskroom"),
        ("claude-code", "receipt does not match"),
        ("claude-code", "does not own this Caskroom"),
    ],
)
def test_only_exact_cask_and_receipt(binaries, tmp_path, token, error, capfd):
    cask = tmp_path / "Caskroom" / token
    target = cask / "2.1.358/claude"
    target.parent.mkdir(parents=True)
    (binaries / "claude").rename(target)
    (binaries / "claude").symlink_to(target)
    (cask / ".metadata").mkdir()
    version = "old" if error == "receipt does not match" else "2.1.358"
    receipt = {"source": {"version": version}, "uninstall_artifacts": [{"binary": ["claude"]}]}
    (cask / ".metadata/INSTALL_RECEIPT.json").write_text(json.dumps(receipt))
    room = tmp_path / "other/Caskroom" if error == "does not own this Caskroom" else cask.parent
    script(binaries / "brew", f'if test "$1" = --caskroom; then echo "{room}"; fi')
    if error:
        with pytest.raises(SystemExit, match="^1$"):
            workspace.main()
    else:
        workspace.main()
    out, err = capfd.readouterr()
    log = (tmp_path / "log").read_text()
    assert "claude update" not in log and "plannotator unchanged" in out
    if error:
        assert "brew upgrade" not in log and error in err
    else:
        assert f"brew upgrade --cask {token}\n" in log and "claude unchanged" in out


def test_managed_agy_is_skipped_and_fails_the_command(binaries, tmp_path, capfd):
    wrapper = tmp_path / "Caskroom/antigravity-cli/1.6.4,123/.homebrew-command-wrappers/agy"
    wrapper.parent.mkdir(parents=True)
    (binaries / "agy").rename(wrapper)
    (binaries / "agy").symlink_to(wrapper)
    with pytest.raises(SystemExit, match="^1$"):
        workspace.main()
    out, err = capfd.readouterr()
    assert "brew upgrade --cask antigravity-cli" in err and "plannotator unchanged" in out
    assert "agy update" not in (tmp_path / "log").read_text()


def test_missing_binary_and_failed_version_recheck_preserve_diagnostics(binaries, capfd):
    (binaries / "codex").unlink()
    script(
        binaries / "claude",
        """
if test "$1" = update; then echo "install failed" >&2; echo failed > "$0.failed"; exit 42; fi
if test -f "$0.failed"; then exit 22; fi
echo "2.1.358 (Claude Code)"
""",
    )
    with pytest.raises(SystemExit, match="^1$"):
        workspace.main()
    out, err = capfd.readouterr()
    assert "codex: not found" in err and "install failed" in err and "42" in err and "22" in err
    assert "plannotator unchanged" in out
