"""Exact INR money handling for BPT-113.

Amounts are stored as integer paise (1 rupee = 100 paise). Floating-point arithmetic is never used
for money: a price is parsed from decimal text, and a total is computed with decimal.Decimal.
A total that is not a whole number of paise is refused rather than rounded.
"""

import re
from decimal import Decimal, InvalidOperation

PAISE_PER_RUPEE = 100
# Largest price per unit a batch may record: 10,00,000 rupees (one crore paise is far above any demo value).
UNIT_PRICE_MAX_PAISE = 100_000_000

# Plain decimal rupees with at most two paise digits: "25", "25.5", "25.50".
_PRICE_PATTERN = re.compile(r"^[0-9]+(\.[0-9]{1,2})?$")


class MoneyError(ValueError):
    """Raised when an amount is malformed, out of range, or cannot be represented exactly in paise."""


def parse_unit_price_paise(value: object) -> int:
    """Convert a rupee price supplied as text (or a whole number) to integer paise.

    Floats are refused: JSON numbers such as 25.1 cannot always be represented exactly in binary, so the
    client must send the price as text. Raises MoneyError with a message that names the problem.
    """
    if isinstance(value, bool):
        raise MoneyError("Price per unit must be an amount in rupees, for example 25 or 25.50.")
    if isinstance(value, int):
        paise = value * PAISE_PER_RUPEE
    elif isinstance(value, str):
        text = value.strip()
        if text.startswith("-"):
            raise MoneyError("Price per unit must be greater than zero.")
        if not _PRICE_PATTERN.match(text):
            if re.match(r"^[0-9]+\.[0-9]{3,}$", text):
                raise MoneyError("Price per unit can have at most two decimal places (paise).")
            raise MoneyError("Price per unit must be an amount in rupees, for example 25 or 25.50.")
        try:
            paise = int(Decimal(text) * PAISE_PER_RUPEE)
        except InvalidOperation as exc:  # pragma: no cover - the pattern already rejects these
            raise MoneyError("Price per unit must be an amount in rupees, for example 25 or 25.50.") from exc
    else:
        raise MoneyError("Price per unit must be an amount in rupees, for example 25 or 25.50.")

    if paise <= 0:
        raise MoneyError("Price per unit must be greater than zero.")
    if paise > UNIT_PRICE_MAX_PAISE:
        raise MoneyError("Price per unit must be 10,00,000 rupees or less.")
    return paise


def quantity_decimal(quantity: float) -> Decimal:
    """Exact decimal value of a stored quantity. repr() yields the shortest text that round-trips the float."""
    return Decimal(repr(float(quantity)))


def total_paise(quantity: float, unit_price_paise: int) -> int:
    """quantity x unit price, in whole paise. Raises MoneyError if the product is not a whole number of paise."""
    product = quantity_decimal(quantity) * Decimal(unit_price_paise)
    if product != product.to_integral_value():
        raise MoneyError(
            "The batch total cannot be represented exactly in paise. Adjust the quantity or the price."
        )
    return int(product)
