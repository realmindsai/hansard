"""Tests for era and party search filters."""
import sys
sys.path.insert(0, "/tank/code/hansard")

from web.app.search import ERAS, get_era_dates


def test_eras_dict_has_all_governments():
    expected = {"kennett", "bracks", "brumby", "baillieu", "napthine", "andrews", "allan"}
    assert expected == set(ERAS.keys())


def test_allan_era_has_no_end_date():
    start, end = ERAS["allan"]
    assert end is None


def test_get_era_dates_known():
    start, end = get_era_dates("andrews")
    assert start == "2014-12-04"
    assert end == "2022-09-26"


def test_get_era_dates_unknown_returns_none_pair():
    result = get_era_dates("nonexistent")
    assert result == (None, None)
