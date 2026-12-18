"""National Provider Identifier check digit (Luhn over the '80840' prefix, per CMS)."""

_NPI_PREFIX = "80840"


def is_valid_npi(npi: str) -> bool:
    digits = "".join(ch for ch in npi if ch.isdigit())
    if len(digits) != 10:
        return False
    total = 0
    for position, char in enumerate(reversed(_NPI_PREFIX + digits)):
        value = int(char)
        if position % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0
