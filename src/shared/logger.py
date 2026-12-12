import logging
from pathlib import Path
from flask import g, has_request_context, request
from shared.utils import get_instance_dir


class SafeFormatter(logging.Formatter):
    """A custom formatter to safely handle missing attributes."""

    def format(self, record):
        if "ip" not in record.__dict__:
            record.ip = "N/A"
        if "correlation_id" not in record.__dict__:
            record.correlation_id = "N/A"
        return super().format(record)


class RequestIPFilter(logging.Filter):
    def __init__(self, max_len=15):
        super().__init__()
        self.max_len = max_len

    def filter(self, record):
        if has_request_context():
            record.ip = request.remote_addr or "None"
        else:
            record.ip = "N/A"
        if has_request_context() and "correlation_id" not in record.__dict__:
            record.correlation_id = getattr(g, "correlation_id", "N/A")
        # record.ip = record.ip.ljust(self.max_len)
        return True


def configure_log(app, logname: str = "app"):

    # Avoid duplicate setup
    for handler in app.logger.handlers[:]:
        app.logger.removeHandler(handler)
        handler.close()
    app.logger.propagate = False

    is_dev = app.debug

    level = logging.DEBUG if is_dev else logging.INFO

    formatter = SafeFormatter(
        "%(asctime)s - %(levelname)s - %(processName)s - %(name)s "
        "[%(ip)s] [%(correlation_id)s] %(message)s"
    )

    console_handler = logging.StreamHandler()
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(RequestIPFilter())
    app.logger.addHandler(console_handler)

    # Debug mode also keeps a separate diagnostic file.
    if is_dev:
        log_file = Path(get_instance_dir(app, f"logs/{logname}_debug.log"))
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        file_handler.addFilter(RequestIPFilter())
        app.logger.addHandler(file_handler)

    # Set overall logger level
    app.logger.setLevel(level)
