"""Tests for party classification of Victorian Hansard members."""
import sys
sys.path.insert(0, "/tank/code/hansard")

from web.db.classify_parties import classify_party, PARTY_LOOKUP


def test_alp_speaker_classified():
    assert classify_party("HON. JACINTA ALLAN") == "ALP"

def test_lib_speaker_classified():
    assert classify_party("HON. MATTHEW GUY") == "LIB"

def test_greens_speaker_classified():
    assert classify_party("DR SAMANTHA RATNAM") == "GRN"

def test_unknown_falls_back_to_ind():
    assert classify_party("XYZZY NOBODY") == "IND"

def test_lookup_contains_major_parties():
    parties = set(PARTY_LOOKUP.values())
    assert "ALP" in parties
    assert "LIB" in parties
    assert "GRN" in parties
