"""Emacs-style word motion in text: a word ends where M-f stops, at the
end of the next run of word characters, not at the start of the one
after it."""


def _isword(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def forward_word(text: str, pos: int) -> int:
    """Where M-f from pos stops: the end of the next word."""
    while pos < len(text) and not _isword(text[pos]):
        pos += 1
    while pos < len(text) and _isword(text[pos]):
        pos += 1
    return pos


def backward_word(text: str, pos: int) -> int:
    """Where M-b from pos stops: the start of the word before."""
    while pos > 0 and not _isword(text[pos - 1]):
        pos -= 1
    while pos > 0 and _isword(text[pos - 1]):
        pos -= 1
    return pos
