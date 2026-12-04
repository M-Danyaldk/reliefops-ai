"""Compare operation dates while preserving yearless source values."""
from datetime import date
import re


def valid_day(value):
    if not isinstance(value,str) or not re.fullmatch(r'(?:\d{4}-)?\d{2}-\d{2}',value):
        return False
    try:
        date.fromisoformat('2000-'+value if len(value)==5 else value)
    except ValueError:
        return False
    return True


def nearest_year(short, reference):
    candidates = []
    for year in range(max(1, reference.year - 1), min(9999, reference.year + 1) + 1):
        try:
            candidates.append(date.fromisoformat(f'{year:04d}-{short}'))
        except ValueError:
            continue
    return min(candidates, key=lambda candidate: abs(candidate - reference))


def date_order(left, right):
    if len(left) == len(right) == 10:
        return (left > right) - (left < right)
    if len(left) == 5 and len(right) == 10:
        return -date_order(right, left)
    first = date.fromisoformat('2000-'+left if len(left)==5 else left)
    second = nearest_year(right, first)
    return (first > second) - (first < second)


def includes_day(days, day):
    return any(date_order(day, candidate) == 0 for candidate in days)
