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


def test_generic_capitalised_anon_forms_are_not_phantom_names():
    assert extract_interjections("The Members interjected.") == [None]
    assert extract_interjections("An Honourable Member interjected.") == [None]


def test_presiding_officer_interjected_is_dropped():
    assert extract_interjections("The SPEAKER interjected.") == []


def test_particle_names():
    assert extract_interjections("Gabrielle de Vietri interjected.") == [
        "Gabrielle de Vietri"
    ]


class TestInterjectorResolution:
    """Hansard records interjectors as title+surname ("Mr Finn", "Ms Crozier",
    "Mr R Smith") — verified on the live corpus 2026-08-18, where ~45% of
    named interjections were unresolved by full-name matching alone."""

    KNOWN = {"bernie finn", "georgie crozier", "ryan smith", "tim smith",
             "gabrielle de vietri", "bev mcarthur", "jacinta allan"}

    def _resolve(self, raw):
        from hansard.interject import build_surname_index, resolve_interjector
        return resolve_interjector(raw, self.KNOWN, build_surname_index(self.KNOWN))

    def test_full_name_still_resolves(self):
        assert self._resolve("Jacinta Allan") == "jacinta allan"

    def test_title_plus_unique_surname(self):
        assert self._resolve("Mr Finn") == "bernie finn"
        assert self._resolve("Ms Crozier") == "georgie crozier"
        assert self._resolve("Mrs McArthur") == "bev mcarthur"

    def test_ambiguous_surname_stays_unresolved(self):
        assert self._resolve("Mr Smith") is None

    def test_initial_disambiguates(self):
        assert self._resolve("Mr R Smith") == "ryan smith"
        assert self._resolve("Mr T Smith") == "tim smith"

    def test_particle_surname(self):
        assert self._resolve("Ms de Vietri") == "gabrielle de vietri"

    def test_unknown_stays_unresolved(self):
        assert self._resolve("Mr Nobody") is None
        assert self._resolve("") is None
