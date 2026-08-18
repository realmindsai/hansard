from hansard.roles import parse_preamble, merge_roles

def test_electorate_and_roles():
    p = parse_preamble("Anthony CARBINES (Ivanhoe – Leader of the House, "
                       "Minister for Police) (09:39): I move —")
    assert p.electorate == "Ivanhoe"
    assert p.roles == ["Leader of the House", "Minister for Police"]

def test_electorate_only():
    p = parse_preamble("Bev McARTHUR (Western Victoria) (10:02): Thank you.")
    assert p.electorate == "Western Victoria"
    assert p.roles == []

def test_em_dash_variant():
    p = parse_preamble("Jacinta ALLAN (Bendigo East — Premier) (14:00): …")
    assert p.electorate == "Bendigo East"
    assert p.roles == ["Premier"]

def test_time_only_parenthetical_is_not_electorate():
    # The SPEAKER has no electorate parenthetical; the first paren is the time.
    assert parse_preamble("The SPEAKER (09:32): Order!") is None

def test_no_preamble():
    assert parse_preamble("I rise to speak on the bill.") is None

def test_compound_role_title_stays_one_role():
    p = parse_preamble("Anthony CARBINES (Ivanhoe – Minister for Corrections, "
                       "Youth Justice and Victim Support) (09:39): I move —")
    assert p.electorate == "Ivanhoe"
    assert p.roles == ["Minister for Corrections, Youth Justice and Victim Support"]

def test_mixed_role_list_still_splits():
    p = parse_preamble("Anthony CARBINES (Ivanhoe – Leader of the House, "
                       "Minister for Corrections, Youth Justice and Victim Support) "
                       "(09:39): I move —")
    assert p.electorate == "Ivanhoe"
    assert p.roles == ["Leader of the House",
                        "Minister for Corrections, Youth Justice and Victim Support"]

def test_merge_roles_ranges_and_clean_electorate():
    rows = [
        {"speaker_key": "anthony carbines", "date": "2023-02-01",
         "text": "Anthony CARBINES (Ivanhoe – Minister for Police) (09:00): A."},
        {"speaker_key": "anthony carbines", "date": "2024-06-01",
         "text": "Anthony CARBINES (Ivanhoe – Minister for Police) (09:00): B."},
        {"speaker_key": "anthony carbines", "date": "2022-01-01",
         "text": "Anthony CARBINES (Ivanhoe) (09:00): C."},
    ]
    roles, electorates = merge_roles(rows)
    assert roles == [{"speaker_key": "anthony carbines",
                      "role": "Minister for Police",
                      "first_seen": "2023-02-01", "last_seen": "2024-06-01",
                      "speech_count": 2}]
    assert electorates == {"anthony carbines": "Ivanhoe"}


def test_tight_em_dash_splits_electorate_from_roles():
    # Real corpus shape (pre-2020 preambles): no spaces around the em dash.
    p = parse_preamble("Gavin JENNINGS (South Eastern Metropolitan—Leader of the "
                       "Government, Special Minister of State) (14:02): I move —")
    assert p.electorate == "South Eastern Metropolitan"
    assert p.roles == ["Leader of the Government", "Special Minister of State"]


def test_hyphenated_electorate_names_do_not_split():
    # ASCII hyphen without spaces is part of the name, never a separator.
    p = parse_preamble("Aiv PUGLIELLI (North-Eastern Metropolitan) (10:15): Thanks.")
    assert p.electorate == "North-Eastern Metropolitan"
    assert p.roles == []
