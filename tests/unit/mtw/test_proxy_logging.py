"""Exercise the launcher, Waitress header handling, and request log formatting."""

import argparse
import signal
from types import SimpleNamespace

import pytest
import waitress
from flask import Flask, request, url_for
from werkzeug.test import Client

from mtw.cli import launch
from shared.logger import configure_log


@pytest.mark.parametrize(
    "component,public_host,proxy",
    [
        ("app", "mtw.example.org", "127.0.0.1"),
        ("app", "mtw.example.org", ""),
        ("app", None, "127.0.0.1"),
        ("app", None, "192.0.2.1"),
        ("worker", None, "127.0.0.1"),
    ],
)
def test_launcher_client_ip_reaches_console_and_file_logs(
    tmp_path, monkeypatch, capsys, component, public_host, proxy
):
    app = Flask(
        f"proxy-logging-{component}-{public_host}-{proxy}", instance_path=str(tmp_path)
    )
    app.config["SERVER_NAME"] = public_host
    monkeypatch.setattr("mtw.cli._wait_for_dependencies", lambda *a: None)
    trusted = component == "app" and proxy == "127.0.0.1"
    configure_log(app)

    @app.get("/")
    def log_request():
        app.logger.info("Client request")
        return {
            "ip": request.remote_addr,
            "scheme": request.scheme,
            "url": url_for("log_request", _external=True),
        }

    factory_module = "application.main" if component == "app" else "worker"
    monkeypatch.setattr(f"{factory_module}.create_app", lambda **kwargs: app)
    create_server = waitress.create_server
    expected_ip = "198.51.100.42" if trusted else "127.0.0.1"

    def make_server(application, **options):
        # Use the real Waitress middleware without accepting network requests.
        options["port"] = 0
        server = create_server(application, _start=False, **options)

        def run():
            try:
                response = Client(server.application).get(
                    "/",
                    headers={
                        "X-Forwarded-For": "192.0.2.2, 198.51.100.42",
                        "X-Forwarded-Host": "spoof.invalid",
                        "X-Forwarded-Prefix": "/bad",
                        "X-Forwarded-Port": "9876",
                        "X-Forwarded-Proto": "https",
                    },
                    environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
                )
                assert response.json == {
                    "ip": expected_ip,
                    "scheme": "https" if trusted else "http",
                    "url": ("https" if trusted else "http")
                    + "://"
                    + (public_host or "localhost")
                    + "/",
                }
            finally:
                server.task_dispatcher.shutdown()

        server.run = run
        return server

    monkeypatch.setattr(waitress, "create_server", make_server)
    settings = SimpleNamespace(
        instance_dir=tmp_path,
        value=lambda key, default: proxy if key == "APP_TRUSTED_PROXY" else default,
    )
    args = argparse.Namespace(
        command=component,
        host="127.0.0.1",
        port=5900,
        prefix="/",
        debug=True,
        threads=1,
        fqdn=public_host,
        relax=False,
    )
    previous = signal.getsignal(signal.SIGTERM)
    try:
        launch(
            settings, args, SimpleNamespace(runtime_config=lambda: tmp_path / "mtw.ini")
        )
        assert signal.getsignal(signal.SIGTERM) == previous
        assert f"[{expected_ip}]" in capsys.readouterr().err
        text = (tmp_path / "logs/app.log").read_text(encoding="utf-8")
        assert f"[{expected_ip}]" in text
        assert "Client request" in text
    finally:
        for handler in app.logger.handlers[:]:
            app.logger.removeHandler(handler)
            handler.close()
