"""Year chart labels (2026-08-19): the SVG stretched its <text> glyphs
(width=100% + preserveAspectRatio=none scales text non-uniformly) and the
final year rendered twice (even-indexed AND loop.last both emitted it).
Labels now live in an HTML grid row outside the stretched SVG."""
from web.app.templates_config import templates


def render(year_counts, chart_query=""):
    tpl = templates.env.get_template("partials/year_chart.html")
    return tpl.render(year_counts=year_counts, chart_query=chart_query)


YEARS = [{"yr": 2018 + i, "n": 100 + i} for i in range(9)]  # 2018..2026


def test_no_text_inside_the_stretched_svg():
    html = render(YEARS)
    svg = html.split("<svg", 1)[1].split("</svg>", 1)[0]
    assert "<text" not in svg


def test_each_label_appears_exactly_once():
    html = render(YEARS)
    for label in ("18", "20", "22", "24", "26"):
        assert html.count(f">{label}<") == 1, label


def test_empty_counts_render_no_chart():
    assert "<svg" not in render([], chart_query="zzz")
