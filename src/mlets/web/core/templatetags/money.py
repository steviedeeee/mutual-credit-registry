"""Template filters for money.

Money is always an integer number of minor units; this is the only place it
becomes a decimal for display.
"""

from __future__ import annotations

from django import template

register = template.Library()


@register.filter
def money(minor, scale=2):
    """Format minor units as a plain decimal string."""
    try:
        minor = int(minor)
        scale = int(scale)
    except (TypeError, ValueError):
        return minor
    sign = "-" if minor < 0 else ""
    digits = str(abs(minor)).rjust(scale + 1, "0")
    if scale == 0:
        return f"{sign}{digits}"
    return f"{sign}{digits[:-scale]}.{digits[-scale:]}"


@register.filter
def signed_money(minor, scale=2):
    """Format minor units with an explicit sign, for a ledger column."""
    text = money(minor, scale)
    if minor and not text.startswith("-"):
        return f"+{text}"
    return text


@register.filter
def thousands(value):
    """Group the integer part with commas."""
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return value


@register.filter
def balance_class(minor):
    """A CSS class for a balance: in credit, in debt, or square."""
    try:
        minor = int(minor)
    except (TypeError, ValueError):
        return "square"
    if minor > 0:
        return "credit"
    if minor < 0:
        return "debt"
    return "square"
