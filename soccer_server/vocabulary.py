"""MCP vocabulary: league/season enums and server ``instructions`` preamble (§1.6)."""

from __future__ import annotations

from collect_data.config import SEASONS, SEASON_TOTAL_LEAGUE, SOFASCORE_TARGET_LEAGUES
from soccer_server.position_config import POSITION_CODES, SORTABLE_STATS

# Competition leagues + synthetic season-total label (matches manifest).
LEAGUE_ENUM: list[str] = sorted(
    list(SOFASCORE_TARGET_LEAGUES) + [SEASON_TOTAL_LEAGUE],
    key=str.lower,
)

SEASON_ENUM: list[str] = list(SEASONS)

POSITION_ENUM: list[str] = list(POSITION_CODES)

MCP_INSTRUCTIONS = f"""Soccer data MCP — season and match analytics over collected SofaScore/Transfermarkt data.

Leagues ({len(LEAGUE_ENUM)}): {", ".join(LEAGUE_ENUM)}.
Seasons: {", ".join(SEASON_ENUM)}.
Position codes: {", ".join(POSITION_ENUM)} (aliases like forward/striker/CB also accepted server-side).

Player tools: pass ``team`` with ``name`` when names collide (e.g. multiple players named Ederson).

Always narrow queries by season and/or league/team. Do not request whole datasets.
Prefer ``get_player`` for one player's season stats (defaults to All Competitions row).
Use ``get_eafc_player_attributes`` for EA FC game ratings/traits, not ``get_player``.

Sortable stats for scout_position (``sort_by``): {", ".join(SORTABLE_STATS)}.
A value of -1 means the stat was not collected for that row — not a real zero.
"""
