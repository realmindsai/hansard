# web/app/constants.py
ERAS: dict[str, tuple[str, str | None]] = {
    "kennett":  ("1992-10-03", "1999-10-18"),
    "bracks":   ("1999-10-20", "2007-07-30"),
    "brumby":   ("2007-07-30", "2010-11-30"),
    "baillieu": ("2010-12-02", "2013-03-06"),
    "napthine": ("2013-03-06", "2014-11-29"),
    "andrews":  ("2014-12-04", "2022-11-25"),  # extended to close 60-day transition gap
    "allan":    ("2022-11-26", None),           # open-ended; use date >= not BETWEEN
}
