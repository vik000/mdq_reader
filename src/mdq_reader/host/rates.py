"""Exchange-rate observations the reader supplies to mdq (R4).

mdq never fetches a rate: a `to <currency>` conversion uses observations the host hands over, picked by a
valuation time (spec extended-markdown 8.8). Until sources and refresh arrive (R5), the reader reads them from
one file in the project, `.mdq-reader/rates.json` under the root:

    {"observations": [
      {"id": "ecb-2026-12-01", "from": "EUR", "to": "USD", "rate": "1.0842",
       "observed_at": "2026-12-01T16:00:00Z", "provider": "ECB", "market": "reference"}
    ]}

`id` and `market` are optional. `rate` is a decimal string (a JSON number is accepted and read as an exact
decimal, never as a float). mdq checks the values themselves (positive rate, ISO 4217 codes, timestamps); this
module checks the shape, so a broken file becomes one clear problem instead of failing every document.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from mdq_reader.host.data import decimal_text
from mdq_reader.host.diagnostics import Diagnostic

__all__ = ["RATES_FILE", "Rates", "Valuation", "choose_valuation", "load_rates"]

RATES_FILE = ".mdq-reader/rates.json"
MAX_BYTES = 1024 * 1024
MAX_OBSERVATIONS = 10_000
_REQUIRED = ("from", "to", "rate", "observed_at", "provider")
_OPTIONAL = ("id", "market")
# The timestamp form mdq accepts (seconds required, optional fraction, Z or an offset).
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})", re.ASCII)


@dataclass(frozen=True)
class Rates:
    """The observations from the rates file (empty if there is none) and the problem with it, if any."""

    observations: tuple[dict[str, str], ...] = ()
    problem: Diagnostic | None = None


def _instant(text: str) -> datetime:
    """For ordering the picker's choices only; mdq does its own exact comparison. The fraction is dropped
    (fromisoformat takes at most 6 digits), which can only tie times less than a second apart."""
    return datetime.fromisoformat(re.sub(r"\.\d+", "", text))


def _bad(message: str) -> Rates:
    return Rates((), Diagnostic("MDQ_READER_BAD_RATES", message, path=RATES_FILE, severity="warning",
                                hint="Currency conversions stay unresolved until the rates file is fixed."))


def load_rates(root: Path) -> Rates:
    """Read `.mdq-reader/rates.json` under `root`. No file: no observations, no problem."""
    path = Path(root) / RATES_FILE
    if not path.is_file():
        return Rates()
    if not path.resolve().is_relative_to(Path(root).resolve()):
        return _bad("the rates file leads outside the project folder")
    if path.stat().st_size > MAX_BYTES:
        return _bad(f"the rates file is larger than {MAX_BYTES} bytes")
    try:
        # parse_float/parse_int: JSON numbers become exact Decimals, never Python floats.
        data = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal, parse_int=Decimal)
    except (UnicodeDecodeError, ValueError) as e:
        return _bad(f"the rates file is not valid JSON: {e}")
    if not isinstance(data, dict) or set(data) != {"observations"} or not isinstance(data["observations"], list):
        return _bad('the rates file must be {"observations": [...]}')
    items = data["observations"]
    if len(items) > MAX_OBSERVATIONS:
        return _bad(f"the rates file has more than {MAX_OBSERVATIONS} observations")
    out: list[dict[str, str]] = []
    for i, item in enumerate(items):
        where = f"observation {i + 1}"
        if not isinstance(item, dict):
            return _bad(f"{where} is not an object")
        unknown = sorted(set(item) - set(_REQUIRED) - set(_OPTIONAL))
        if unknown:
            return _bad(f"{where} has unknown keys: {', '.join(unknown)}")
        missing = [k for k in _REQUIRED if k not in item]
        if missing:
            return _bad(f"{where} misses: {', '.join(missing)}")
        obs: dict[str, str] = {}
        for k, v in item.items():
            if v is None and k in _OPTIONAL:
                continue
            if k == "rate" and isinstance(v, Decimal):
                v = decimal_text(v)
            if not isinstance(v, str):
                return _bad(f"{where}: {k} must be a string")
            obs[k] = v
        try:
            Decimal(obs["rate"])
        except InvalidOperation:
            return _bad(f"{where}: rate is not a decimal number")
        try:
            if not _TIMESTAMP.fullmatch(obs["observed_at"]):
                raise ValueError
            _instant(obs["observed_at"])
        except ValueError:
            return _bad(f"{where}: observed_at must be a real time like 2026-12-01T16:00:00Z")
        out.append(obs)
    return Rates(tuple(out))


@dataclass(frozen=True)
class Valuation:
    """The valuation time used for currency conversions, and the times the picker offers."""

    value: str | None  # passed to mdq; None = no observations at all (conversions are unresolved)
    is_default: bool  # True: the latest observation time, because the user picked none
    choices: tuple[str, ...]  # every distinct observation time, oldest first


def choose_valuation(rates: Rates, requested: str | None) -> tuple[Valuation, Diagnostic | None]:
    """The valuation time to compile with. Default: the latest observation in the rates file, so reopening the
    same files gives the same numbers (the reader never uses the clock). A requested time must have the form mdq
    accepts; a malformed one is reported and ignored."""
    choices = tuple(sorted({o["observed_at"] for o in rates.observations}, key=lambda t: (_instant(t), t)))
    default = choices[-1] if choices else None
    if requested is None:
        return Valuation(default, True, choices), None
    try:
        ok = bool(_TIMESTAMP.fullmatch(requested)) and _instant(requested) is not None
    except ValueError:
        ok = False
    if not ok:
        problem = Diagnostic("MDQ_READER_BAD_VALUATION", f"valuation time {requested!r} is not like "
                             "2026-12-01T16:00:00Z", severity="warning",
                             hint="The latest observation time is used instead.")
        return Valuation(default, True, choices), problem
    return Valuation(requested, False, choices), None
