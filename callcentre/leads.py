"""Read a lead list from CSV text, reporting every row that cannot be used."""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass

from engine.calls import normalise_uk_number

MAX_ROWS = 20_000
_NUMBER_COLUMNS = ("phone", "phone_number", "number", "mobile", "mobile_number", "telephone", "tel")
_NO = {"", "no", "n", "false", "0", "none", "unknown", "?"}


@dataclass(frozen=True)
class Lead:
    number: str
    details: dict[str, str]
    consent: str  # where and when they agreed to AI calls, empty if the list does not say


def column_name(raw: str) -> str:
    return re.sub(r"\W+", "_", raw.strip().lower()).strip("_")


def read_leads(text: str) -> tuple[list[Lead], list[dict]]:
    """Returns the usable leads and the problems, as {"row": n, "problem": "..."}."""
    text = text.lstrip("\ufeff")
    first_line = text.split("\n", 1)[0]
    delimiter = max(",;\t", key=first_line.count)
    rows = csv.reader(io.StringIO(text), delimiter=delimiter)
    try:
        header = [column_name(c) for c in next(rows)]
    except StopIteration:
        raise ValueError("The lead list is empty") from None
    number_at = next((header.index(c) for c in _NUMBER_COLUMNS if c in header), None)
    if number_at is None:
        raise ValueError("The lead list needs a column called phone, number or mobile")
    if len(set(header)) != len(header):
        raise ValueError("Two columns in the lead list have the same name")

    leads, problems, seen = [], [], {}
    try:
        for n, row in enumerate(rows, start=2):
            if not any(cell.strip() for cell in row):
                continue
            if n > MAX_ROWS + 1:
                raise ValueError(f"Lead lists can hold up to {MAX_ROWS:,} rows. Split this one up")
            if len(row) > len(header):
                problems.append({"row": n, "problem": "More cells than columns"})
                continue
            cells = {name: cell.strip() for name, cell in zip(header, row) if name}
            raw = row[number_at].strip() if number_at < len(row) else ""
            # Spreadsheets drop the leading 0, so put it back before checking.
            if re.fullmatch(r"[1-9]\d{8,9}", raw):
                raw = "0" + raw
            try:
                number = normalise_uk_number(raw)
            except ValueError:
                problems.append({"row": n, "problem": "Not a UK phone number" if raw else "No phone number"})
                continue
            if number in seen:
                problems.append({"row": n, "problem": f"Same number as row {seen[number]}"})
                continue
            seen[number] = n
            consent = cells.pop("consent", "")
            consent = "" if consent.lower() in _NO else consent
            cells.pop(header[number_at], None)
            leads.append(Lead(number, cells, consent))
    except csv.Error as e:
        raise ValueError(f"The lead list could not be read as CSV ({e})") from None
    return leads, problems


def read_numbers(text: str) -> tuple[list[str], int]:
    """Pull UK numbers out of pasted text or a TPS file. Returns them with a count of lines skipped."""
    numbers, skipped = {}, 0
    for piece in re.split(r"[\n,;\t]+", text.lstrip("\ufeff")):
        piece = piece.strip().strip('"')
        if not piece:
            continue
        try:
            numbers[normalise_uk_number(piece)] = True
        except ValueError:
            skipped += 1
    return list(numbers), skipped
