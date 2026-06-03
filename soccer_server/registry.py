"""MCP tool registry: name → description, JSON Schema, callable."""

from __future__ import annotations

from soccer_server.tools import (
    tool_compare_players,
    tool_compare_teams,
    tool_data_status,
    tool_get_club_elo,
    tool_get_eafc_player_attributes,
    tool_get_match,
    tool_get_player,
    tool_get_player_form,
    tool_get_player_history,
    tool_get_player_match_log,
    tool_get_player_shot_map,
    tool_get_sofascore_match,
    tool_get_team_stats,
    tool_scout_position,
)
from soccer_server.position_config import SORTABLE_STATS
from soccer_server.vocabulary import LEAGUE_ENUM, POSITION_ENUM, SEASON_ENUM

_LEAGUE_PROP = {
    "type": "string",
    "enum": LEAGUE_ENUM,
    "description": "Competition name",
}
_SEASON_PROP = {
    "type": "string",
    "enum": SEASON_ENUM,
    "description": "Season label, e.g. 2024-2025",
}
_POSITION_PROP = {
    "type": "string",
    "enum": POSITION_ENUM,
    "description": "Broad position code (aliases like forward/CB also accepted)",
}

TOOLS = {
    "get_player": {
        "description": (
            "Season stats for one player: xG, xAG, SofaScore rating, goals, minutes, "
            "market value, contract. Defaults to a single All Competitions row. "
            "Pass team with name when names collide. Use get_eafc_player_attributes for EA FC ratings."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Player name (partial match OK)"},
                "season": _SEASON_PROP,
                "league": _LEAGUE_PROP,
                "team": {"type": "string", "description": "Club name to disambiguate"},
                "breakdown": {
                    "type": "boolean",
                    "description": "If true, return per-competition rows instead of All Competitions only",
                },
                "full_stats": {
                    "type": "boolean",
                    "description": "Deprecated; ignored. Full curated stats are always returned.",
                },
            },
            "required": ["name"],
        },
        "fn": tool_get_player,
    },
    "scout_position": {
        "description": (
            "Rank players by position (F/M/D/GK) with optional sort_by, budget, and age filters. "
            "Returns position-relevant headline stats. Always set league and/or season to narrow results."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "position": _POSITION_PROP,
                "league": _LEAGUE_PROP,
                "season": _SEASON_PROP,
                "sort_by": {
                    "type": "string",
                    "enum": SORTABLE_STATS,
                    "description": "Stat to rank by (default depends on position)",
                },
                "min_minutes": {
                    "type": "integer",
                    "description": "Minimum minutes played (default 270)",
                },
                "max_age": {"type": "number", "description": "Maximum player age"},
                "max_market_value_eur": {
                    "type": "number",
                    "description": "Budget cap in EUR (e.g. 20000000 for €20m)",
                },
                "limit": {"type": "integer", "description": "Max results (default 15)"},
            },
            "required": ["position"],
        },
        "fn": tool_scout_position,
    },
    "compare_players": {
        "description": (
            "Compare players side-by-side. Each subject can use a different season. "
            "Pass team on a subject when names collide. Stats union covers all positions in the comparison."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "subjects": {
                    "type": "array",
                    "description": "Players to compare, each with own scope",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "season": _SEASON_PROP,
                            "league": _LEAGUE_PROP,
                            "team": {"type": "string"},
                        },
                        "required": ["name"],
                    },
                },
                "names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Legacy: same season for all (use subjects instead)",
                },
                "season": _SEASON_PROP,
            },
        },
        "fn": tool_compare_players,
    },
    "get_eafc_player_attributes": {
        "description": (
            "EA FC (SoFIFA) game attributes for a player: overall, pace, shooting, traits, etc. "
            "Not season performance — use get_player for match stats. Pass team to disambiguate names."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Player name"},
                "team": {"type": "string", "description": "Club name to disambiguate"},
            },
            "required": ["name"],
        },
        "fn": tool_get_eafc_player_attributes,
    },
    "get_match": {
        "description": (
            "Get shot-level data and/or player rosters for a specific match identified by "
            "its Understat match_id integer. "
            "Shot fields: player, minute, result, X, Y, xG, situation, shot_type. "
            "Roster fields: player, position, minutes, goals, xG, assists, xA, xGChain, xGBuildup."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "match_id": {"type": "integer", "description": "Understat match ID"},
                "include": {
                    "type": "string",
                    "description": "'shots', 'rosters', or 'both' (default 'both')",
                },
            },
            "required": ["match_id"],
        },
        "fn": tool_get_match,
    },
    "get_sofascore_match": {
        "description": (
            "SofaScore match-level data (requires collect_data --sofascore-matches-only or full run). "
            "Use SofaScore match_id, or home_team + away_team with optional league/season to resolve id. "
            "include: 'all' (default), 'shots', 'team_stats', 'player_stats', or 'momentum'. "
            "period: 'ALL', '1ST', or '2ND' for team_stats rows only (default ALL)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "match_id": {"type": "integer", "description": "SofaScore event id"},
                "home_team": {
                    "type": "string",
                    "description": "Home club name (with away_team if no match_id)",
                },
                "away_team": {"type": "string", "description": "Away club name"},
                "league": _LEAGUE_PROP,
                "season": _SEASON_PROP,
                "include": {
                    "type": "string",
                    "description": "all | shots | team_stats | player_stats | momentum",
                },
                "period": {"type": "string", "description": "ALL | 1ST | 2ND for team_stats slice"},
                "limit": {"type": "integer", "description": "Max rows for shots/player_stats (default 500)"},
            },
            "required": [],
        },
        "fn": tool_get_sofascore_match,
    },
    # Not exposed over MCP — available in code for open-source users (§2.8).
    # "get_club_elo": { ... "fn": tool_get_club_elo },
    "get_player_history": {
        "description": (
            "Per-match form history from Understat (Big 5 leagues). "
            "type='form': xG, goals, assists, minutes, and match context per appearance. "
            "Current Transfermarkt valuation and contract are on unified rows via get_player, "
            "not time-series history."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Player name"},
                "type": {
                    "type": "string",
                    "description": "'form' only (default 'form')",
                },
                "season": _SEASON_PROP,
                "league": _LEAGUE_PROP,
                "limit": {"type": "integer", "description": "Max records to return (default 50)"},
            },
            "required": ["name"],
        },
        "fn": tool_get_player_history,
    },
    # Ops / health-check only — not exposed over MCP (§2.10).
    # "data_status": { ... "fn": tool_data_status },
    "get_player_match_log": {
        "description": (
            "Per-match SofaScore stats for a player: rating, xG, xGoT, xA, goals, assists, "
            "shots, passes, opponent, home/away. Requires SofaScore match collection."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Player name (partial match)"},
                "season": _SEASON_PROP,
                "league": _LEAGUE_PROP,
                "team": {"type": "string"},
                "limit": {"type": "integer", "description": "Max matches (default 20)"},
                "home_only": {"type": "boolean"},
                "away_only": {"type": "boolean"},
            },
            "required": ["name"],
        },
        "fn": tool_get_player_match_log,
    },
    # Folded into windowed match tool in PR3 — impl kept, not registered (§2.12).
    # "get_player_form": { ... "fn": tool_get_player_form },
    "get_team_stats": {
        "description": (
            "Team season aggregates from SofaScore matches: avg xG for/against, possession, "
            "shots, big chances, home/away xG splits. Optional ClubElo context."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "team": {"type": "string", "description": "Club name (partial match)"},
                "season": _SEASON_PROP,
                "league": _LEAGUE_PROP,
                "limit": {"type": "integer", "description": "Max rows (default 5)"},
            },
            "required": ["team"],
        },
        "fn": tool_get_team_stats,
    },
    "compare_teams": {
        "description": (
            "Compare two or more teams side-by-side on season aggregates (xG, possession, shots)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Team names (at least 2)",
                },
                "season": _SEASON_PROP,
                "league": _LEAGUE_PROP,
            },
            "required": ["names"],
        },
        "fn": tool_compare_teams,
    },
    "get_player_shot_map": {
        "description": (
            "Shot-level data for a player: coordinates, xG, body part, situation, plus "
            "season shot profile aggregates when available."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "season": _SEASON_PROP,
                "league": _LEAGUE_PROP,
                "limit": {"type": "integer", "description": "Max shot rows (default 100)"},
            },
            "required": ["name"],
        },
        "fn": tool_get_player_shot_map,
    },
}
