"""MCP tool registry: name → description, JSON Schema, callable."""

from __future__ import annotations

from soccer_server.tools import (
    tool_compare_players,
    tool_compare_teams,
    tool_get_eafc_player_attributes,
    tool_get_match,
    tool_get_match_player_stats,
    tool_get_match_shots,
    tool_get_player,
    tool_get_player_match_stats,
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
_MATCH_FIXTURE_PROPS = {
    "home_team": {
        "type": "string",
        "description": "Home club name (with away_team and season)",
    },
    "away_team": {"type": "string", "description": "Away club name"},
    "league": _LEAGUE_PROP,
    "season": _SEASON_PROP,
    "match_id": {
        "type": "integer",
        "description": "Optional SofaScore match id if already known",
    },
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
    "get_team_stats": {
        "description": (
            "Team season stats and league standings (W/D/L, points, GF/GA) plus avg xG, possession, shots. "
            "Defaults to All Competitions row when the team played multiple competitions. Optional ClubElo."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "team": {"type": "string", "description": "Club name (partial match OK)"},
                "season": _SEASON_PROP,
                "league": _LEAGUE_PROP,
                "breakdown": {
                    "type": "boolean",
                    "description": "If true, return per-competition rows instead of All Competitions only",
                },
            },
            "required": ["team"],
        },
        "fn": tool_get_team_stats,
    },
    "compare_teams": {
        "description": (
            "Compare teams side-by-side on season stats + standings. Each subject can use a different season. "
            "Defaults to All Competitions row per team."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "subjects": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "team": {"type": "string"},
                            "season": _SEASON_PROP,
                            "league": _LEAGUE_PROP,
                        },
                        "required": ["team"],
                    },
                },
                "names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Legacy: same season/league for all (use subjects instead)",
                },
                "season": _SEASON_PROP,
                "league": _LEAGUE_PROP,
            },
        },
        "fn": tool_compare_teams,
    },
    "get_match": {
        "description": (
            "Lean match overview for ONE fixture: score, date, round, and two team stat blocks "
            "(possession, xG, big chances, shots, GK saves). Use home_team + away_team + season. "
            "For shots use get_match_shots; for player lines use get_match_player_stats."
        ),
        "inputSchema": {
            "type": "object",
            "properties": dict(_MATCH_FIXTURE_PROPS),
            "required": [],
        },
        "fn": tool_get_match,
    },
    "get_match_player_stats": {
        "description": (
            "ALL players in ONE match — match-centric axis. Curated per-player match stats. "
            "Resolve fixture with home_team + away_team + season (or match_id). Optional player filter."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                **dict(_MATCH_FIXTURE_PROPS),
                "player": {
                    "type": "string",
                    "description": "Optional player name filter within the match",
                },
            },
            "required": [],
        },
        "fn": tool_get_match_player_stats,
    },
    "get_match_shots": {
        "description": (
            "All shots in ONE match (both teams). Optional player filter for one player's shot map. "
            "Resolve fixture with home_team + away_team + season. xG/coordinates keep native precision."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                **dict(_MATCH_FIXTURE_PROPS),
                "player": {
                    "type": "string",
                    "description": "Optional: only this player's shots in the match",
                },
            },
            "required": [],
        },
        "fn": tool_get_match_shots,
    },
    "get_player_match_stats": {
        "description": (
            "ONE player across a WINDOW of matches — player-centric axis. "
            "Required: match_days (round labels) OR start_date + end_date. "
            "Optional include_summary for form aggregates. Pass team to disambiguate names."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Player name (partial match)"},
                "team": {"type": "string", "description": "Club to disambiguate"},
                "season": _SEASON_PROP,
                "league": _LEAGUE_PROP,
                "match_days": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Round labels to include (e.g. matchday numbers as strings)",
                },
                "start_date": {
                    "type": "string",
                    "description": "ISO date lower bound (with end_date)",
                },
                "end_date": {
                    "type": "string",
                    "description": "ISO date upper bound (with start_date)",
                },
                "limit": {"type": "integer", "description": "Max matches returned (default 20)"},
                "include_summary": {
                    "type": "boolean",
                    "description": "Add avg rating, goals, home/away split over the window",
                },
                "summary_only": {
                    "type": "boolean",
                    "description": "Return only the summary block, no per-match rows",
                },
            },
            "required": ["name"],
        },
        "fn": tool_get_player_match_stats,
    },
}
