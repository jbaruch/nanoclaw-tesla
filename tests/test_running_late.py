"""Native-only consumer contracts; no provider, vehicle or outbound effects."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import late_ipc
from support import ROOT, load_script

cli = load_script("tessie-running-late", "tessie-late")
precheck = load_script("tessie-running-late", "tessie-late-precheck")
callback = load_script("tessie-running-late", "tessie-late-callback-v1")
adapter = load_script("tessie-ops", "tessie-argv")


@pytest.mark.parametrize(
    ("session", "operation"),
    [("maintenance", "status"), ("maintenance-time-sensitive", "poll")],
)
def test_closed_ipc_payload_uses_actual_native_transport_shape(
    monkeypatch, tmp_path, session, operation
):
    request_id = "00112233445566778899aabbccddeeff"
    (tmp_path / "tasks").mkdir()
    (tmp_path / "input").mkdir()
    elapsed = [0.0]
    observed = []
    expected = {
        "type": "tessie_late_request",
        "requestId": request_id,
        "sessionName": session,
        "payload": {"schema_version": 1, "operation": operation},
    }

    def receive(seconds):
        elapsed[0] += seconds
        if observed:
            return
        task = tmp_path / "tasks" / f"tessie-{request_id}.json"
        request = json.loads(task.read_text())
        observed.append(request)
        assert task.stat().st_mode & 0o777 == 0o600
        # Independent host fixture accepts only the actual late envelope. An
        # old producer hard-coded to tessie_request gets an error, not success.
        reply = (
            {"schema_version": 1, "status": 200, "data": {"attempts": 0}}
            if request == expected
            else {"schema_version": 1, "error": {"code": "unsupported", "message": "held"}}
        )
        (tmp_path / "input" / f"_script_result_{request_id}.json").write_text(json.dumps(reply))

    real_native = late_ipc.native_type()
    bridge = real_native(
        tmp_path, monotonic=lambda: elapsed[0], sleep=receive, request_id=lambda: request_id
    )
    monkeypatch.setenv("NANOCLAW_SESSION_NAME", session)
    monkeypatch.setattr(late_ipc, "native_type", lambda: lambda: bridge)
    assert late_ipc.call(operation) == {"attempts": 0}
    assert observed == [expected]
    assert not list((tmp_path / "tasks").glob("*.tmp"))
    assert not list((tmp_path / "input").iterdir())
    monkeypatch.setattr(late_ipc, "native_type", lambda: pytest.fail("unexpected IPC"))
    with pytest.raises(ValueError):
        late_ipc.call("send", {"approved": "true"})
    with pytest.raises(ValueError):
        late_ipc.call("poll", {"receipt": "pretend"})


def test_cli_preserves_literal_event_and_recipient_without_body_or_approval(monkeypatch, capsys):
    calls = []

    def invoke(op, fields):
        calls.append((op, fields))
        return {"proposal_id": "1" * 64, "text": "Exact native card", "buttons": []}

    monkeypatch.setattr(cli, "call", invoke)
    assert (
        cli.main(
            ["prepare", "--event-id", "literal$(no shell)", "--recipient", "waiting@example.test"]
        )
        == 0
    )
    assert calls == [
        ("prepare", {"event_id": "literal$(no shell)", "recipient": "waiting@example.test"})
    ]
    assert json.loads(capsys.readouterr().out)["text"] == "Exact native card"


@pytest.mark.parametrize(
    "args",
    [
        ["poll", "--recipient", "waiting@example.test"],
        ["status", "--event-id", "event"],
        ["prepare", "--event-id", "event"],
        ["cancel", "--proposal-id", "invalid"],
        ["poll", "--approved"],
        ["poll", "--role", "main"],
        ["poll", "--receipt", "native-looking"],
    ],
)
def test_real_stdin_cli_cannot_extend_authority(args):
    done = subprocess.run(
        [sys.executable, str(ROOT / "skills/tessie-running-late/scripts/tessie-late.py"), *args],
        input="",
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2
    assert done.stdout == ""
    assert "Traceback" not in done.stderr


@pytest.mark.parametrize(
    ("name", "argument", "status"),
    [
        ("tessie-late-precheck.py", "--unexpected", 2),
        ("tessie-late.py", "--unexpected", 2),
        ("tessie-late-callback-v1.py", "invalid", 1),
    ],
)
def test_direct_entry_points_refuse_invalid_arguments_before_host_access(name, argument, status):
    done = subprocess.run(
        [str(ROOT / "skills/tessie-running-late/scripts" / name), argument],
        input="",
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )
    assert done.returncode == status
    assert done.stdout == ""
    assert done.stderr and "Traceback" not in done.stderr


def test_missing_native_reply_is_redacted_and_never_retried(monkeypatch, capsys):
    calls = []

    def fail(*args):
        calls.append(args)
        raise RuntimeError("private provider credential")

    monkeypatch.setattr(cli, "call", fail)
    assert cli.main(["status"]) == 1
    out = capsys.readouterr()
    assert out.out == "" and "private provider" not in out.err
    assert "preserve" in out.err and len(calls) == 1


def test_precheck_never_wakes_for_success_or_native_hold(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["precheck"])
    monkeypatch.setattr(
        precheck, "call", lambda _: {"owner_sent": 1, "recipient_sent": 1, "held": 0}
    )
    assert precheck.main() == 0
    assert json.loads(capsys.readouterr().out)["wake_agent"] is False

    def fail(_):
        raise RuntimeError("private body")

    monkeypatch.setattr(precheck, "call", fail)
    assert precheck.main() == 1
    out = capsys.readouterr()
    assert json.loads(out.out) == {"wake_agent": False, "data": {"reason": "native_hold"}}
    assert "private body" not in out.err
    monkeypatch.setattr(sys, "argv", ["precheck", "--approved"])
    assert precheck.main() == 2


def test_native_install_incomplete_refuses_developer_fallback(tmp_path, monkeypatch):
    native = tmp_path / "tessl__tessie-ops"
    native.mkdir()
    monkeypatch.setattr(late_ipc, "OPS", native / "scripts")
    with pytest.raises(ValueError, match="Reinstall"):
        late_ipc.native_type()


def test_installed_skill_refuses_fallback_when_prefixed_provider_is_absent(tmp_path, monkeypatch):
    skills = tmp_path / "skills"
    monkeypatch.setattr(
        late_ipc,
        "__file__",
        str(skills / "tessl__tessie-running-late" / "scripts" / "late_ipc.py"),
    )
    monkeypatch.setattr(late_ipc, "OPS", skills / "tessl__tessie-ops" / "scripts")
    # Keep the real development transport present. Only a checkout may use it.
    assert (late_ipc.DEV_OPS / "tessie_native.py").is_file()
    with pytest.raises(ValueError, match="Reinstall"):
        late_ipc.native_type()


def test_literal_adapter_resolves_only_new_co_shipped_target():
    import base64

    payload = {"script": "tessie-late", "argv": ["cancel", "--proposal-id", "1" * 64]}
    token = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    target, args = adapter.decode_argv(token)
    assert target == ROOT / "skills/tessie-running-late/scripts/tessie-late.py"
    assert args == payload["argv"]


def test_callback_execs_only_fixed_compiled_host_consumer(tmp_path, monkeypatch):
    target = tmp_path / "dist/host-plugins/tessie-late/callback-cli.js"
    target.parent.mkdir(parents=True)
    target.write_text("fixed synthetic consumer")
    monkeypatch.setenv("NANOCLAW_CALLBACK_HOST_ROOT", str(tmp_path))
    monkeypatch.setenv("NANOCLAW_CALLBACK_NODE", sys.executable)
    observed = []

    def capture(executable, args, env):
        observed.append((executable, args, env["LOG_LEVEL"]))

    monkeypatch.setattr(callback.os, "execve", capture)
    monkeypatch.chdir(tmp_path)
    callback.run(["A" * 22])
    assert observed == [(Path(sys.executable), [sys.executable, str(target), "A" * 22], "warn")]
    with pytest.raises(ValueError):
        callback.run(["A" * 22, "--approved"])
    target.unlink()
    regular = tmp_path / "other-consumer.js"
    regular.write_text("other synthetic consumer")
    target.symlink_to(regular)
    with pytest.raises(ValueError):
        callback.run(["A" * 22])
    assert len(observed) == 1


def _host_error_bridge(monkeypatch, tmp_path, code):
    """Synthetic host fixture: one schema-1 error reply; records every request."""
    request_id = "ffeeddccbbaa99887766554433221100"
    (tmp_path / "tasks").mkdir()
    (tmp_path / "input").mkdir()
    elapsed = [0.0]
    requests = []

    def receive(seconds):
        elapsed[0] += seconds
        task = tmp_path / "tasks" / f"tessie-{request_id}.json"
        if task.exists():
            requests.append(json.loads(task.read_text()))
            task.unlink()
            reply = {"schema_version": 1, "error": {"code": code, "message": "private detail"}}
            (tmp_path / "input" / f"_script_result_{request_id}.json").write_text(json.dumps(reply))

    bridge = late_ipc.native_type()(
        tmp_path, monotonic=lambda: elapsed[0], sleep=receive, request_id=lambda: request_id
    )
    monkeypatch.setenv("NANOCLAW_SESSION_NAME", "maintenance-time-sensitive")
    monkeypatch.setattr(late_ipc, "native_type", lambda: lambda: bridge)
    return requests


def test_precheck_provider_updating_is_single_attempt_retryable_noop(monkeypatch, tmp_path, capsys):
    requests = _host_error_bridge(monkeypatch, tmp_path, "provider_updating")
    monkeypatch.setattr(sys, "argv", ["precheck"])
    monkeypatch.setattr(precheck, "call", late_ipc.call)
    assert precheck.main() == 0
    out = capsys.readouterr()
    assert json.loads(out.out) == {"wake_agent": False, "data": {"reason": "provider_updating"}}
    assert out.err == "" and "private detail" not in out.out
    assert len(requests) == 1


@pytest.mark.parametrize("code", ["late_held", "unsupported", "journal_version", "policy_version"])
def test_precheck_other_host_errors_still_fail(monkeypatch, tmp_path, capsys, code):
    requests = _host_error_bridge(monkeypatch, tmp_path, code)
    monkeypatch.setattr(sys, "argv", ["precheck"])
    monkeypatch.setattr(precheck, "call", late_ipc.call)
    assert precheck.main() == 1
    out = capsys.readouterr()
    assert json.loads(out.out) == {"wake_agent": False, "data": {"reason": "native_hold"}}
    assert "do not resend" in out.err and "private detail" not in out.err
    assert len(requests) == 1


def test_provider_updating_outside_poll_still_fails(monkeypatch, tmp_path):
    requests = _host_error_bridge(monkeypatch, tmp_path, "provider_updating")
    monkeypatch.setenv("NANOCLAW_SESSION_NAME", "maintenance")
    with pytest.raises(Exception) as caught:
        late_ipc.call("status")
    assert getattr(caught.value, "code", None) == "host_denied"
    assert len(requests) == 1
