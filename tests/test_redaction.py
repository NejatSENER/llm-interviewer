import pytest

from app.redaction import redact


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("mail me at jane.doe@example.com please", "EMAIL"),
        ("call +90 532 123 45 67 tomorrow", "PHONE"),
        ("my id is 12345678901", "NATIONAL_ID"),
        ("card 4111 1111 1111 1111", "CARD"),
        ("born on 03/04/1985", "DATE"),
    ],
)
def test_masks_personal_data(text, label):
    clean, counts = redact(text)
    assert f"[{label}]" in clean
    assert counts[label] == 1


def test_leaves_normal_text_alone():
    text = "I take two pills a day, usually around 8 in the morning."
    assert redact(text) == (text, {})
