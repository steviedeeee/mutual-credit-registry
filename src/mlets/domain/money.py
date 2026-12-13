"""Money as integer minor units.

The legacy schema stored money as Clarion scaled decimals with a
per-member "fractional remainder" column (CHARGEFRACT) to paper over
rounding. Here, money is *always* an integer number of minor units, and
the scale is a property of the community. There is no fractional remainder
hanging around inside an amount.

All arithmetic is exact. Decimals appear only at the edges: parsing user
input and rendering output.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any

from .errors import MoneyError

MAX_SCALE = 6


class Rounding(StrEnum):
    """How to round a Decimal that cannot be represented exactly."""

    HALF_UP = "half_up"
    HALF_EVEN = "half_even"
    DOWN = "down"          # toward zero
    FLOOR = "floor"        # toward negative infinity

    @property
    def decimal_mode(self) -> str:
        return {
            Rounding.HALF_UP: ROUND_HALF_UP,
            Rounding.HALF_EVEN: ROUND_HALF_EVEN,
            Rounding.DOWN: ROUND_DOWN,
            Rounding.FLOOR: ROUND_FLOOR,
        }[self]


@dataclass(frozen=True, slots=True)
class Money:
    """An exact monetary amount in minor units (e.g. cents).

    >>> Money(1234, scale=2)
    Money(minor=1234, scale=2)
    >>> str(Money(1234, scale=2))
    '12.34'
    >>> str(Money(-5, scale=2))
    '-0.05'
    """

    minor: int
    scale: int = 2

    def __post_init__(self) -> None:
        if not isinstance(self.minor, int) or isinstance(self.minor, bool):
            raise MoneyError(f"minor units must be an int, got {type(self.minor).__name__}")
        if not isinstance(self.scale, int) or isinstance(self.scale, bool):
            raise MoneyError(f"scale must be an int, got {type(self.scale).__name__}")
        if not 0 <= self.scale <= MAX_SCALE:
            raise MoneyError(f"scale must be between 0 and {MAX_SCALE}, got {self.scale}")

    # -- construction ---------------------------------------------------

    @classmethod
    def zero(cls, scale: int = 2) -> Money:
        return cls(0, scale)

    @classmethod
    def from_decimal(
        cls,
        value: Decimal | str | int,
        scale: int = 2,
        rounding: Rounding = Rounding.HALF_UP,
    ) -> Money:
        """Convert from a decimal amount, rounding explicitly."""
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
        quantum = Decimal(1).scaleb(-scale)
        quantised = dec.quantize(quantum, rounding=rounding.decimal_mode)
        return cls(int(quantised.scaleb(scale)), scale)

    @classmethod
    def parse(cls, text: str, scale: int = 2) -> Money:
        """Parse user input such as '12.34' or '-0.05'."""
        cleaned = (text or "").strip().replace(",", "").replace(" ", "")
        if not cleaned:
            raise MoneyError("amount is empty")
        try:
            return cls.from_decimal(Decimal(cleaned), scale=scale, rounding=Rounding.HALF_UP)
        except Exception as exc:
            raise MoneyError(f"cannot parse amount {text!r}") from exc

    # -- arithmetic -----------------------------------------------------

    def _check_scale(self, other: Money) -> None:
        if self.scale != other.scale:
            raise MoneyError(f"cannot combine scales {self.scale} and {other.scale}")

    def __add__(self, other: Money) -> Money:
        self._check_scale(other)
        return Money(self.minor + other.minor, self.scale)

    def __sub__(self, other: Money) -> Money:
        self._check_scale(other)
        return Money(self.minor - other.minor, self.scale)

    def __neg__(self) -> Money:
        return Money(-self.minor, self.scale)

    def __abs__(self) -> Money:
        return Money(abs(self.minor), self.scale)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        return self.minor == other.minor and self.scale == other.scale

    def __hash__(self) -> int:
        return hash((self.minor, self.scale))

    # -- comparison -----------------------------------------------------

    def _cmp_key(self, other: Money) -> tuple[int, int]:
        self._check_scale(other)
        return (self.minor, self.scale)

    def __lt__(self, other: Money) -> bool:
        return self._cmp_key(other)[0] < other.minor

    def __le__(self, other: Money) -> bool:
        return self._cmp_key(other)[0] <= other.minor

    def __gt__(self, other: Money) -> bool:
        return self._cmp_key(other)[0] > other.minor

    def __ge__(self, other: Money) -> bool:
        return self._cmp_key(other)[0] >= other.minor

    # -- rendering ------------------------------------------------------

    def to_decimal(self) -> Decimal:
        return Decimal(self.minor).scaleb(-self.scale)

    def __str__(self) -> str:
        if self.scale == 0:
            return str(self.minor)
        sign = "-" if self.minor < 0 else ""
        digits = str(abs(self.minor)).rjust(self.scale + 1, "0")
        whole, frac = digits[:-self.scale], digits[-self.scale :]
        return f"{sign}{whole}.{frac}"

    def __repr__(self) -> str:
        return f"Money(minor={self.minor}, scale={self.scale})"

    def to_json(self) -> dict[str, Any]:
        return {"minor": self.minor, "scale": self.scale, "amount": str(self)}
