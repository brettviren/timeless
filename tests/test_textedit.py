from timeless.textedit import backward_word, forward_word


def test_words():
    text = "hello, big world\nnext"
    assert forward_word(text, 0) == 5
    assert forward_word(text, 5) == 10
    assert forward_word(text, 16) == 21
    assert forward_word(text, 21) == 21
    assert backward_word(text, 21) == 17
    assert backward_word(text, 17) == 11
    assert backward_word(text, 8) == 7
    assert backward_word(text, 0) == 0
