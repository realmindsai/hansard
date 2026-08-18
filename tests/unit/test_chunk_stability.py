"""Chunking must be insensitive to paragraph breaks (hansard-klo).

Restoring paragraph structure to speeches.text is a display fix. Chunking is
token-based, so if the chunker saw the new "\\n\\n" separators it would shift
every boundary and invalidate all ~156k stored embeddings — turning a template
change into hours of re-encoding on a box that is already memory-pressured.

Collapsing whitespace at chunk time decouples the two: the stored record gains
its structure, the vectors stay byte-identical. Keyword search is unaffected
either way because chunks.tsv is a generated column and to_tsvector already
ignores whitespace.

The cost, accepted deliberately: search *snippets* stay single-paragraph. They
are short excerpts, so there is nothing to lose there.
"""
import pytest

from web.db.embed import chunk_text


class _WordEncoder:
    """Stand-in for tiktoken: splits on spaces so boundaries are inspectable.

    Not a mock of behaviour under test — chunk_text's contract is "slice the
    token stream into overlapping windows", and this makes the token stream
    legible. The real encoder is exercised by the embedding job itself.
    """

    def encode(self, text):
        return text.split(" ")

    def decode(self, tokens):
        return " ".join(tokens)


@pytest.fixture
def enc():
    return _WordEncoder()


def _speech(paragraphs: int, words: int) -> tuple[str, str]:
    """Return (structured, flat) forms of the same speech."""
    paras = [" ".join(f"w{p}x{i}" for i in range(words)) for p in range(paragraphs)]
    return "\n\n".join(paras), " ".join(paras)


def test_paragraph_breaks_do_not_change_chunks(enc):
    """The whole point: same words in, same chunks out."""
    structured, flat = _speech(paragraphs=8, words=400)
    assert chunk_text(structured, enc) == chunk_text(flat, enc)


def test_chunk_count_is_unchanged_by_structure(enc):
    structured, flat = _speech(paragraphs=20, words=500)
    assert len(chunk_text(structured, enc)) == len(chunk_text(flat, enc))


def test_chunks_carry_no_paragraph_separators(enc):
    """A newline reaching the encoder is the bug this guards against."""
    structured, _ = _speech(paragraphs=6, words=300)
    assert all("\n" not in c for c in chunk_text(structured, enc))


def test_no_words_are_lost_to_collapsing(enc):
    structured, _ = _speech(paragraphs=5, words=200)
    joined = " ".join(chunk_text(structured, enc))
    for word in structured.split():
        assert word in joined


def test_short_speech_still_yields_one_chunk(enc):
    assert chunk_text("First para.\n\nSecond para.", enc) == ["First para. Second para."]
