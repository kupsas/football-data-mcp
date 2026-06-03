"""Position codes, aliases, headline stats, and default sort metrics (§1.9)."""

from __future__ import annotations

from typing import Literal

PositionCode = Literal["F", "M", "D", "GK"]

# Broad position bucket from SofaScore ``pos`` (e.g. "F S", "D M S").
GENERIC_STATS: list[str] = [
    "sofascore_rating",
    "minutes",
    "goals",
    "assists",
]

POSITION_SPECIFIC: dict[PositionCode, list[str]] = {
    "F": ["xg", "shots", "xag", "key_passes"],
    "M": ["xag", "key_passes", "pass_completion_pct", "tackles_won"],
    "D": ["tackles_won", "interceptions", "aerials_won_pct", "duels_won", "pass_completion_pct"],
    "GK": ["saves", "clean_sheets", "goals_conceded", "goals_prevented"],
}

DEFAULT_SORT: dict[PositionCode, str] = {
    "F": "goals",
    "M": "xag",
    "D": "tackles_won",
    "GK": "saves",
}

# English aliases → position code (lowercase keys).
_ALIASES: dict[str, PositionCode] = {}
for _code, _words in {
    "F": (
        "f",
        "fw",
        "forward",
        "forwards",
        "striker",
        "strikers",
        "attacker",
        "attackers",
        "st",
        "cf",
    ),
    "M": (
        "m",
        "mf",
        "mid",
        "midfielder",
        "midfielders",
        "cm",
        "dm",
        "am",
    ),
    "D": (
        "d",
        "df",
        "defender",
        "defenders",
        "defence",
        "defense",
        "cb",
        "fullback",
        "full-back",
        "rb",
        "lb",
    ),
    "GK": ("gk", "goalkeeper", "goalkeepers", "keeper", "goalie"),
}.items():
    for w in _words:
        _ALIASES[w] = _code  # type: ignore[assignment]

POSITION_CODES: tuple[PositionCode, ...] = ("F", "M", "D", "GK")

# Curated stats valid for ``sort_by`` on scout_position (union of generic + all position sets).
SORTABLE_STATS: list[str] = sorted(
    set(GENERIC_STATS)
    | set(POSITION_SPECIFIC["F"])
    | set(POSITION_SPECIFIC["M"])
    | set(POSITION_SPECIFIC["D"])
    | set(POSITION_SPECIFIC["GK"])
    | {"market_value_eur", "contract_expiration", "tackles", "shots", "xg", "xag"}
)


def resolve_position(raw: str | None) -> PositionCode | None:
    """Map user/LLM position string to F/M/D/GK."""
    if not raw or not str(raw).strip():
        return None
    s = str(raw).strip()
    low = s.lower()
    if low in _ALIASES:
        return _ALIASES[low]
    up = s.upper()
    if up in POSITION_CODES:
        return up  # type: ignore[return-value]
    # SofaScore composite: primary letter is first token's first char
    first = up.split()[0][:1] if up else ""
    if first in POSITION_CODES:
        return first  # type: ignore[return-value]
    if "GK" in up:
        return "GK"
    return None


def pos_column_matches_code(pos_value: object, code: PositionCode) -> bool:
    """True when unified ``pos`` belongs to the broad bucket (F/M/D/GK)."""
    if pos_value is None or (isinstance(pos_value, float) and str(pos_value) == "nan"):
        return False
    s = str(pos_value).strip().upper()
    if not s:
        return False
    if code == "GK":
        return s.startswith("G") or "GK" in s
    return s.startswith(code)


def headline_stats(codes: list[PositionCode]) -> list[str]:
    """Union of generic + position-specific columns for one or more positions."""
    seen: set[str] = set()
    out: list[str] = []
    for c in GENERIC_STATS:
        if c not in seen:
            out.append(c)
            seen.add(c)
    for code in codes:
        for c in POSITION_SPECIFIC.get(code, []):
            if c not in seen:
                out.append(c)
                seen.add(c)
    return out


def default_sort(code: PositionCode) -> str:
    return DEFAULT_SORT[code]


def position_code_from_row(pos_value: object) -> PositionCode | None:
    """Infer bucket from a unified row's ``pos`` column."""
    if pos_value is None:
        return None
    s = str(pos_value).strip().upper()
    if not s:
        return None
    if s.startswith("G") or "GK" in s:
        return "GK"
    for code in ("F", "M", "D"):
        if s.startswith(code):
            return code
    return resolve_position(s)
