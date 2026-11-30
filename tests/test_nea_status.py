import pytest

from app.services.checking import is_licensed


@pytest.mark.parametrize(
    "status",
    [
        "Not licensed", "Unlicensed", "UNREGISTERED", "Licence expired", "Suspended until 2027",
        "Revoked (2025)", "De-registered", "deregistered", "Cancelled", "Inactive", "Invalid",
        "No licence", "Non-compliant", "Pending renewal", "Under suspension", "Blacklisted",
    ],
)  # fmt: skip
def test_any_wording_of_unlicensed_is_unlicensed(status: str) -> None:
    assert not is_licensed(status)


@pytest.mark.parametrize("status", ["licensed", "Active", "Valid", "Registered", "Licence renewed"])
def test_licensed_wordings_still_count(status: str) -> None:
    assert is_licensed(status)


@pytest.mark.parametrize("end", ["\n", "\r\n", "\r"])
def test_nea_lists_with_any_line_ending(end: str) -> None:
    from app.routers.admin import parse_nea_csv

    rows = parse_nea_csv(f"﻿Name,Status{end}Tausi Agency,Active{end}Other,Expired{end}")
    assert rows == [("Tausi Agency", "Active"), ("Other", "Expired")]


def test_a_file_csv_cannot_read_is_refused() -> None:
    from fastapi import HTTPException

    from app.routers.admin import parse_nea_csv

    with pytest.raises(HTTPException) as refused:
        parse_nea_csv("Name\n" + "x" * 140_000)
    assert refused.value.status_code == 422


@pytest.mark.parametrize(
    "status",
    ["Active, licence no. 123", "Licence No 45", "Valid, expires 31/12/2027", "Expiry 2027"],
)
def test_numbers_and_dates_are_not_bad_news(status: str) -> None:
    assert is_licensed(status)


def test_bad_news_past_the_forty_characters_kept_still_counts() -> None:
    from app.routers.admin import parse_nea_csv

    long = "Licensed recruitment agency, licence was revoked"
    [(_, kept)] = parse_nea_csv(f'Name,Status\nTausi,"{long}"\n')
    assert not is_licensed(kept)
