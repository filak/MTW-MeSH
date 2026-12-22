"""Bundled server, config precedence, upstream health, and signal lifecycle."""

from contextlib import nullcontext
from pathlib import Path
import signal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mtw import cli
from mtw.locking import exclusive


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("MTW_INSTANCE_DIR", str(tmp_path))
    monkeypatch.delenv("MTW_CONFIG", raising=False)
    for name in (
        "APP_BIND",
        "APP_PORT",
        "APP_THREADS",
        "APP_PREFIX",
        "APP_TRUSTED_PROXY",
        "WORKER_THREADS",
        "WORKER_PORT",
        "WORKER_BIND",
        "STARTUP_ATTEMPTS",
        "STARTUP_INTERVAL",
    ):
        monkeypatch.delenv("MTW_" + name, raising=False)
    config = tmp_path / "conf/mtw.ini"
    config.parent.mkdir(exist_ok=True)
    config.write_text("[management]\n", encoding="utf-8")
    app = SimpleNamespace(
        config=dict(
            SERVER_NAME="example.org",
            WORKER_HOST="http://worker:5903/",
            SPARQL_HOST="http://fuseki:3030/",
        )
    )
    factory = Mock(return_value=app)
    monkeypatch.setattr("application.main.create_app", factory)
    monkeypatch.setattr("worker.create_app", factory)
    create = Mock()
    monkeypatch.setattr("waitress.create_server", create)
    response = SimpleNamespace(status=200, read=lambda size: b"MTW Worker API")
    probe = Mock(return_value=nullcontext(response))
    monkeypatch.setattr(cli, "urlopen", probe)
    return SimpleNamespace(config=config, factory=factory, create=create, probe=probe)


@pytest.mark.parametrize("role,port", [("app", 5900), ("worker", 5903)])
def test_defaults(service, role, port, monkeypatch):
    monkeypatch.setenv("FLASK_DEBUG", "1")
    assert cli.main([role]) == 0
    opts = service.create.call_args.kwargs
    assert (opts["host"], opts["port"], opts["threads"]) == ("127.0.0.1", port, 2)
    assert opts["clear_untrusted_proxy_headers"] and "trusted_proxy" not in opts
    assert (
        not opts["expose_tracebacks"] and not service.factory.call_args.kwargs["debug"]
    )
    assert "use_reloader" not in opts
    if role == "app":
        assert opts["url_prefix"] == "/mtw" and opts["url_scheme"] == "https"
        assert [c.args[0] for c in service.probe.call_args_list] == [
            "http://worker:5903/",
            "http://fuseki:3030/$/ping",
        ]
    else:
        service.probe.assert_not_called()


def test_server_precedence(service, monkeypatch):
    service.config.write_text(
        "[management]\nAPP_THREADS=4\nAPP_PORT=6000\nAPP_PREFIX=nested/mtw/\n"
    )
    monkeypatch.setenv("MTW_APP_THREADS", "5")
    monkeypatch.setenv("MTW_APP_PORT", "6001")
    assert cli.main(["app"]) == 0
    opts = service.create.call_args.kwargs
    assert (opts["threads"], opts["port"], opts["url_prefix"]) == (
        5,
        6001,
        "/nested/mtw",
    )
    assert (
        cli.main(
            [
                "app",
                "--set",
                "management.APP_THREADS=6",
                "--port",
                "6002",
                "--prefix",
                "/",
            ]
        )
        == 0
    )
    opts = service.create.call_args.kwargs
    assert (opts["threads"], opts["port"], opts["url_prefix"]) == (6, 6002, "")
    assert cli.main(["app", "--set", "management.APP_THREADS=6", "--threads", "3"]) == 0
    assert service.create.call_args.kwargs["threads"] == 3


@pytest.mark.parametrize(
    "value",
    [
        "APP_BIND= ",
        "APP_BIND=*:80",
        "APP_PORT=0",
        "APP_PORT=65536",
        "APP_THREADS=-1",
        "APP_THREADS=unknown",
        "APP_PREFIX=../path",
        "APP_TRUSTED_PROXY=*",
        "APP_TRUSTED_PROXY=0.0.0.0",
        "STARTUP_ATTEMPTS=0",
        "STARTUP_INTERVAL=-1",
    ],
)
def test_invalid_settings_rejected_before_factory(service, value):
    assert cli.main(["app", "--set", "management." + value]) == 1
    service.factory.assert_not_called()
    service.create.assert_not_called()


def test_retry_then_ready(service, monkeypatch):
    sleep = Mock()
    monkeypatch.setattr(cli.time, "sleep", sleep)
    response = service.probe.return_value
    service.probe.side_effect = [TimeoutError(), response, response]
    assert cli.main(["app", "--set", "management.STARTUP_INTERVAL=3"]) == 0
    sleep.assert_called_once_with(3)
    service.create.assert_called_once()


@pytest.mark.parametrize("worker_ok", [True, False])
def test_failure_releases_lock_and_removes_ini(service, tmp_path, worker_ok, caplog):
    bad = nullcontext(SimpleNamespace(status=200, read=lambda size: b"wrong"))
    service.probe.side_effect = ([service.probe.return_value] if worker_ok else []) + (
        [TimeoutError()] * 2 if worker_ok else [bad] * 2
    )
    assert (
        cli.main(
            [
                "app",
                "--set",
                "management.STARTUP_ATTEMPTS=2",
                "--set",
                "management.STARTUP_INTERVAL=0",
            ]
        )
        == 1
    )
    assert "attempt 2/2" in caplog.text
    service.create.assert_not_called()
    assert not Path(service.factory.call_args.kwargs["config_path"]).exists()
    with exclusive(tmp_path / ".app.lock"):
        pass


@pytest.mark.parametrize(
    "sig",
    [signal.SIGTERM, signal.SIGINT]
    + ([signal.SIGBREAK] if hasattr(signal, "SIGBREAK") else []),
)
def test_shutdown(service, tmp_path, sig):
    previous = signal.getsignal(sig)
    server = service.create.return_value

    def run():
        with pytest.raises(OSError), exclusive(tmp_path / ".worker.lock"):
            pytest.fail("worker lock was not held")
        signal.raise_signal(sig)

    server.run.side_effect = run
    assert cli.main(["worker"]) == 130
    assert signal.getsignal(sig) == previous
    server.close.assert_called_once_with()
    assert not Path(service.factory.call_args.kwargs["config_path"]).exists()
    with exclusive(tmp_path / ".worker.lock"):
        pass


def test_shutdown_retains_storage_until_dispatcher_and_requests_finish(
    service, tmp_path
):
    from threading import Event, Thread
    from waitress.task import ThreadedTaskDispatcher
    from mtw.locking import busy

    server = service.create.return_value
    pending = Mock()
    service.factory.return_value.extensions = {"mtw_worker_requests": pending}
    dispatcher = ThreadedTaskDispatcher()
    server.task_dispatcher = dispatcher
    entered, finish = Event(), Event()

    def task():
        entered.set()
        finish.wait(10)

    dispatcher.set_thread_count(1)
    dispatcher.add_task(SimpleNamespace(service=task))
    assert entered.wait(5)
    results = []

    def release():
        with dispatcher.thread_exit_cv:
            dispatcher.thread_exit_cv.wait_for(
                lambda: dispatcher.stop_count, timeout=0.3
            )
        results.append(busy(tmp_path / ".app.lock"))
        finish.set()

    waiter = Thread(target=release)
    server.close.side_effect = waiter.start
    pending.close.side_effect = lambda: results.append(
        not dispatcher.threads and busy(tmp_path / ".app.lock")
    )
    try:
        assert cli.main(["app"]) == 0
    finally:
        finish.set()
        waiter.join(5)
    assert results == [True, True]
    assert not busy(tmp_path / ".app.lock")


def test_frozen_app_uses_external_static_files(tmp_path, monkeypatch):
    import sys
    from application import main
    from flask import Flask

    captured = []

    def capture(*args, **kwargs):
        captured.append(Flask(*args, **kwargs))
        raise StopIteration

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "mtw.exe"))
    monkeypatch.setattr(main, "Flask", capture)
    with pytest.raises(StopIteration):
        main.create_app(instance_path=str(tmp_path / "instance"))
    assert Path(captured[0].static_folder) == tmp_path / "static"
    assert (
        Path(captured[0].root_path) / captured[0].template_folder
        == tmp_path / "templates"
    )


def test_shutdown_while_waiting_for_worker(service, tmp_path):
    previous = signal.getsignal(signal.SIGTERM)
    service.probe.side_effect = lambda *a, **kw: signal.raise_signal(signal.SIGTERM)
    assert cli.main(["app"]) == 130
    service.create.assert_not_called()
    assert signal.getsignal(signal.SIGTERM) == previous
    assert not Path(service.factory.call_args.kwargs["config_path"]).exists()
    with exclusive(tmp_path / ".app.lock"):
        pass
