"""Mask contact details before prompt construction or analyzer persistence."""

import re

EMAIL = re.compile(r"[\w.+%-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
PHONE = re.compile(r"(?<!\w)(?:\+?\d{1,3}[\t .-]*)?(?:\(\d{2,5}\)|\d)[\d\t .()-]{6,19}\d(?!\w)")
ADDRESS = re.compile(r"""(?imx)
    (?:\b(?:home[ ]|current[ ]|permanent[ ]|mailing[ ]|postal[ ])?address\b[ \t]*[:\-]?[ \t]*(?:\r?\n)?[^\n|]*)
    |(?:\b(?:flat|apartment|apt|house|plot|unit|building|block|p\.?o\.?[ ]box)\b[ .\#:-]*\d[^\n|]*)
    |(?:\b\d{1,6}[\w/-]*[ ,]+[^\n|]{0,65}?\b(?:street|st|avenue|ave|lane|ln|road|rd|drive|dr|boulevard|blvd|way|nagar|marg|sector|circle|court|ct|place)\b[^\n|]*)
    |(?:^[ \t]*(?:location|city|residence|pin[ ]?code|zip)[ \t]*[:\-][^\n|]*)
""")


def redact(value: str | None) -> str | None:
    if value is None:
        return None
    value = EMAIL.sub("[email]", value)
    value = ADDRESS.sub("[address]", value)
    return PHONE.sub(lambda m: "[phone]" if sum(c.isdigit() for c in m[0]) >= 9 else m[0], value)
