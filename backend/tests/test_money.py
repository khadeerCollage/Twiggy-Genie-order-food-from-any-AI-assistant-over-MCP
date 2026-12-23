"""Amounts are written the Indian way, as on the website."""

import pytest

from app.services.money import rupees


@pytest.mark.parametrize(
    "amount, written",
    [(0, "₹0"), (99, "₹99"), (343, "₹343"), (2000, "₹2,000"), (2352, "₹2,352"), (123456, "₹1,23,456"), (12345678, "₹1,23,45,678"), (-500, "-₹500")],
)
def test_amounts_use_indian_grouping(amount, written):
    assert rupees(amount) == written
