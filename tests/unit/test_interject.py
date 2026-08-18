from hansard.interject import extract_interjections


def test_named_interjection():
    text = "We have seen – Lily D'Ambrosio interjected. Emma KEALY: Oh, here we go."
    assert extract_interjections(text) == ["Lily D'Ambrosio"]


def test_anonymous_forms():
    assert extract_interjections("with ministers – Members interjecting. The "
                                 "SPEAKER: Order!") == [None]
    assert extract_interjections("A member interjected.") == [None]
    assert extract_interjections("Honourable members interjecting —") == [None]


def test_speaker_calls_to_order_are_not_interjections():
    assert extract_interjections("The SPEAKER: Order! The member will resume.") == []
    assert extract_interjections("The PRESIDENT: Order!") == []


def test_multiple_and_curly_apostrophe():
    text = ("Kim O’Keeffe interjected. Later, Members interjecting. "
            "Then Danny O'Brien interjected again.")
    assert extract_interjections(text) == ["Kim O’Keeffe", None, "Danny O'Brien"]


def test_no_interjections():
    assert extract_interjections("A quiet speech about roads.") == []
