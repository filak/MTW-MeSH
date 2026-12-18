"""Statistics bars retain their segments without CSP-blocked inline styles."""

from pathlib import Path
from xml.etree import ElementTree

import pytest
from flask import url_for
from jinja2 import Environment, FileSystemLoader


@pytest.mark.parametrize(
    "initial,actual,total,old,new,completed,maximum",
    [
        (20, 35, 100, 20, 15, 35, 100),
        (0, 0, 0, 0, 0, 0, 1),
        (50, 25, 100, 25, 0, 25, 100),
        (20, 120, 100, 20, 80, 100, 100),
        (-10, -5, 100, 0, 0, 0, 100),
        (1, 2, 3, 100 / 3, 100 / 3, 2, 3),
    ],
)
def test_stats_progress_segments(
    web_app, initial, actual, total, old, new, completed, maximum
):
    templates = Path(__file__).resolve().parents[3] / "src/application/templates"
    env = Environment(loader=FileSystemLoader(templates), autoescape=True)
    env.filters["numberFormat"] = str
    env.globals["deepGet"] = lambda *args: 0
    env.globals["url_for"] = url_for
    template = env.get_template("snips/stats.html")
    with web_app.test_request_context():
        module = template.make_module({"initial": {}, "actual": {}, "config": {}})
    markup = module.stats_progress("test-bar", "Terms", initial, actual, total)
    bar = ElementTree.fromstring(markup)

    assert bar.attrib["role"] == "progressbar"
    assert int(bar.attrib["aria-valuenow"]) == completed
    assert int(bar.attrib["aria-valuemax"]) == maximum
    assert not any("style" in element.attrib for element in bar.iter())
    assert bar.find("style") is None
    svg = bar.find("svg")
    assert svg.attrib["aria-hidden"] == "true"
    segments = svg.findall("rect")
    assert len(segments) == 2
    assert segments[0].attrib["class"] == "text-success"
    assert segments[1].attrib["class"] == "text-info"
    assert float(segments[0].attrib["width"]) == pytest.approx(old)
    assert float(segments[1].attrib["x"]) == pytest.approx(old)
    assert float(segments[1].attrib["width"]) == pytest.approx(new)
