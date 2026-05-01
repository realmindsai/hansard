"""Tests for era and party search filters."""
from web.app.constants import ERAS
from web.app.search import get_era_dates


def test_eras_dict_has_all_governments():
    expected = {"kennett", "bracks", "brumby", "baillieu", "napthine", "andrews", "allan"}
    assert expected == set(ERAS.keys())


def test_allan_era_has_no_end_date():
    start, end = ERAS["allan"]
    assert end is None


def test_get_era_dates_known():
    start, end = get_era_dates("andrews")
    assert start == "2014-12-04"
    assert end == "2022-11-25"  # corrected from 2022-09-26 to close 60-day transition gap


def test_get_era_dates_unknown_returns_none_pair():
    result = get_era_dates("nonexistent")
    assert result == (None, None)


def test_mark_terms_escapes_html_before_wrapping():
    from markupsafe import Markup
    from web.app.templates_config import _mark_terms
    result = _mark_terms("Hello <World>", "hello")
    assert isinstance(result, Markup)
    assert "&lt;World&gt;" in result      # XSS-escaped
    assert "<mark>Hello</mark>" in result # match wrapped, original case preserved


def test_mark_terms_is_case_insensitive():
    from web.app.templates_config import _mark_terms
    result = _mark_terms("The Housing Minister spoke", "housing")
    assert "<mark>Housing</mark>" in result


def test_mark_terms_multi_term():
    from web.app.templates_config import _mark_terms
    result = _mark_terms("stamp duty reform", "stamp duty")
    assert "<mark>stamp</mark>" in result
    assert "<mark>duty</mark>" in result
