"""Words spelt with look-alike letters of other alphabets are read as people see them."""

import unicodedata

import pytest

from app.services import verify

FEE = "a fee to apply or get hired"


@pytest.mark.parametrize(
    "text",
    [
        "Registration f\u0435\u0435 of 500",
        "REG\u0406STRATION F\u0415\u0415",
        "r\u0435gistr\u0430ti\u043en fee",
        "registrati\u03bfn fee",
        "\u0391PPLICATION FEE",
        "medical \ua730\u1d07\u1d07",
        "traini\u0274\u0262 fee",
        "TRAI\u039dING FEE",
        "TRAINING F\u0415\u0395",
        "inter\u03bdiew fee",
        "\u0422RAINING FEE",
        "\u041cEDICAL FEE",
        "f\u0435\u200be registration f\u0435\u200be",
    ],
)
def test_fee_words_in_borrowed_letters(text: str) -> None:
    assert FEE in verify.fee_phrases(text)


@pytest.mark.parametrize("address", ["hr@gm\u0430il.com", "hr@GM\u0410IL.C\u041eM"])
def test_personal_email_in_borrowed_letters(address: str) -> None:
    assert verify.email_domains(address) == ["gmail.com"]


@pytest.mark.parametrize("text", ["W\u04bbats\u0410pp us", "whats\u03b1pp", "\u0461 wa.m\u0435"])
def test_whatsapp_in_borrowed_letters(text: str) -> None:
    assert verify.has_phone_or_whatsapp(text)


def test_every_lookalike_reads_as_one_ascii_letter() -> None:
    tables = (verify._LOOKALIKE_CAPITALS, verify._LOOKALIKES)
    for table in tables:
        for source, target in table.items():
            assert source > 127 and chr(target).isascii() and chr(target).isalpha()
            assert unicodedata.category(chr(source)) in ("Lu", "Ll", "Lo"), hex(source)
    # Written as code points, so check the letters by name too.
    for source, target in verify._LOOKALIKES.items():
        name = unicodedata.name(chr(source))
        if "SMALL CAPITAL" in name:
            assert name.rsplit(" ", 1)[1].lower() == chr(target), name


@pytest.mark.parametrize(
    "text",
    [
        # Ordinary writing in those alphabets isn't turned into a warning.
        "\u0418\u0449\u0435\u043c \u0438\u043d\u0436\u0435\u043d\u0435\u0440\u0430 "
        "\u0432 \u041d\u0430\u0439\u0440\u043e\u0431\u0438",
        "\u0396\u03b7\u03c4\u03b5\u03af\u03c4\u03b1\u03b9 "
        "\u03bc\u03b7\u03c7\u03b1\u03bd\u03b9\u03ba\u03cc\u03c2",
        "Caf\u00e9 manager, KSh 80,000 a month",
        "We never ask anyone for money",
    ],
)
def test_ordinary_text_is_left_alone(text: str) -> None:
    assert verify.fee_phrases(text) == [] and verify.email_domains(text) == []
    assert not verify.has_phone_or_whatsapp(text)
