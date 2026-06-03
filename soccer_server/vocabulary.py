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

Match tools (10 total — pick the right axis):
- ``get_match``: lean overview for one fixture (home_team + away_team + season).
- ``get_match_player_stats``: ALL players in ONE match (match-centric).
- ``get_player_match_stats``: ONE player over a WINDOW of matches — requires match_days OR start_date+end_date.
- ``get_match_shots``: shots for one match; optional ``player`` filter.

Team tools: ``get_team_stats`` / ``compare_teams`` default to All Competitions when available.
``points`` is null on All Competitions rows (competition-specific).

Sortable stats for scout_position (``sort_by``): {", ".join(SORTABLE_STATS)}.
A value of -1 means the stat was not collected for that row — not a real zero.
"""
