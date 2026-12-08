"""Shared template registration for the web application and worker."""

import sys
from pathlib import Path

from flask import Blueprint, Flask
from shared.sparql_terms import FILTERS


def register_shared_templates(app: Flask) -> None:
    app.jinja_env.filters.update(FILTERS)
    template_dir = (
        Path(sys.executable).resolve().parent / "templates"
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent / "templates"
    )
    app.register_blueprint(
        Blueprint("shared_templates", __name__, template_folder=str(template_dir))
    )
