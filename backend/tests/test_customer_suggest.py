"""Suggestions while typing a customer ID on a new enquiry: by customer ID only, nearest first."""

from app.lakehouse import id_matches

ROWS = [{"customer_id": f"BOB-C{n:04d}", "full_name": f"Person {n}"} for n in (7, 28, 280, 281, 284, 289, 290, 1028, 128, 2)]


def ids(q):
    return [r["customer_id"] for r in id_matches(ROWS, q)]


def test_two_digits_suggest_every_id_that_starts_with_them():
    assert ids("28") == ["BOB-C0028", "BOB-C0280", "BOB-C0281", "BOB-C0284", "BOB-C0289"]


def test_more_digits_narrow_it_down_and_the_full_id_works_in_any_form():
    assert ids("284") == ids("BOB-C0284") == ids("bob-c284") == ids("C0284") == ["BOB-C0284"]
    assert ids("028") == ["BOB-C0280", "BOB-C0281", "BOB-C0284", "BOB-C0289"]  # typed with its leading zero


def test_only_customer_ids_are_matched():
    assert ids("Person") == [] and ids("98765") == [] and ids("SYNP") == []
