"""PR3: unified match/team parquets wired into MCP tools (synthetic DuckDB)."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd
import pytest

from collect_data.config import SEASON_TOTAL_LEAGUE
from soccer_server.data_loading import collapse_team_season_results
from soccer_server.output_schema import serialize_team_match_row, serialize_team_season_row
from soccer_server.registry import TOOLS
from soccer_server.tools import (
    tool_compare_teams,
    tool_get_match,
    tool_get_match_player_stats,
    tool_get_match_shots,
    tool_get_player_match_stats,
    tool_get_team_stats,
)


def test_removed_pr3_tools_not_in_registry() -> None:
    for name in (
        "get_sofascore_match",
        "get_player_history",
        "get_player_match_log",
        "get_player_shot_map",
    ):
        assert name not in TOOLS


def test_registry_has_pr3_tools() -> None:
    for name in (
        "get_match",
        "get_match_player_stats",
        "get_match_shots",
        "get_player_match_stats",
    ):
        assert name in TOOLS
    assert len(TOOLS) == 10


def test_collapse_team_all_competitions() -> None:
    df = pd.DataFrame(
        [
            {"team": "FC A", "league": "England Premier League", "season": "2024-2025", "points": 60},
            {"team": "FC A", "league": SEASON_TOTAL_LEAGUE, "season": "2024-2025", "points": None},
        ]
    )
    out = collapse_team_season_results(df, breakdown=False)
    assert len(out) == 1
    assert out.iloc[0]["league"] == SEASON_TOTAL_LEAGUE


def test_serialize_team_season_row() -> None:
    row = pd.Series(
        {
            "team": "FC A",
            "league": SEASON_TOTAL_LEAGUE,
            "season": "2024-2025",
            "wins": 20,
            "points": None,
            "avg_xg_for": 1.55,
        }
    )
    d = serialize_team_season_row(row)
    assert d["wins"] == 20
    assert d["points"] is None
    assert d["avg_xg_for"] in (1.5, 1.55, 1.6)


def test_serialize_team_match_row() -> None:
    row = pd.Series(
        {
            "team": "FC A",
            "is_home": True,
            "ball_possession": 55.0,
            "expected_goals": 2.34,
        }
    )
    d = serialize_team_match_row(row)
    assert d["expected_goals"] in (2.3, 2.34)
    assert "team" in d


@pytest.fixture
def mock_unified_tables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch db.table_empty and db.query for PR3 tool unit tests."""

    team_match = pd.DataFrame(
        [
            {
                "match_id": 100,
                "team": "Home FC",
                "is_home": True,
                "period": "ALL",
                "league": "England Premier League",
                "season": "2024-2025",
                "home_team": "Home FC",
                "away_team": "Away FC",
                "match_date": "2025-01-15",
                "round": "20",
                "home_score": 2,
                "away_score": 1,
                "ball_possession": 55.0,
                "expected_goals": 1.8,
                "big_chances": 3.0,
                "total_shots": 12.0,
                "goalkeeper_saves": 4.0,
            },
            {
                "match_id": 100,
                "team": "Away FC",
                "is_home": False,
                "period": "ALL",
                "league": "England Premier League",
                "season": "2024-2025",
                "home_team": "Home FC",
                "away_team": "Away FC",
                "match_date": "2025-01-15",
                "round": "20",
                "home_score": 2,
                "away_score": 1,
                "ball_possession": 45.0,
                "expected_goals": 1.1,
                "big_chances": 1.0,
                "total_shots": 8.0,
                "goalkeeper_saves": 6.0,
            },
        ]
    )
    team_season = pd.DataFrame(
        [
            {
                "team": "Home FC",
                "league": SEASON_TOTAL_LEAGUE,
                "season": "2024-2025",
                "matches": 30,
                "wins": 18,
                "draws": 5,
                "losses": 7,
                "goals_for": 55,
                "goals_against": 30,
                "goal_difference": 25,
                "points": None,
                "avg_xg_for": 1.9,
                "avg_xg_against": 1.0,
                "avg_possession": 58.0,
                "avg_shots": 14.0,
                "avg_big_chances_for": 2.5,
                "home_avg_xg_for": 2.1,
                "away_avg_xg_for": 1.7,
            },
            {
                "team": "Away FC",
                "league": SEASON_TOTAL_LEAGUE,
                "season": "2024-2025",
                "matches": 30,
                "wins": 10,
                "draws": 8,
                "losses": 12,
                "goals_for": 40,
                "goals_against": 45,
                "goal_difference": -5,
                "points": None,
                "avg_xg_for": 1.2,
                "avg_xg_against": 1.4,
                "avg_possession": 48.0,
                "avg_shots": 11.0,
                "avg_big_chances_for": 1.8,
                "home_avg_xg_for": 1.3,
                "away_avg_xg_for": 1.1,
            },
        ]
    )
    player_match = pd.DataFrame(
        [
            {
                "match_id": 100,
                "player_name": "Test Star",
                "team": "Home FC",
                "season": "2024-2025",
                "league": "England Premier League",
                "match_date": "2025-01-15",
                "round": "20",
                "rating": 7.5,
                "goals": 1,
                "assists": 0,
                "xg": 0.8,
                "minutes_played": 90,
                "is_home": True,
                "home_team": "Home FC",
                "away_team": "Away FC",
            }
        ]
    )
    shots = pd.DataFrame(
        [
            {
                "match_id": 100,
                "shot_id": 100001,
                "player_name": "Test Star",
                "minute": 23,
                "xg": 0.42,
                "xgot": 0.38,
                "player_x": 0.85,
                "player_y": 0.55,
                "goal_mouth_x": 0.5,
                "goal_mouth_y": 0.5,
                "shot_type": "RightFoot",
                "situation": "RegularPlay",
                "body_part": "RightFoot",
                "is_home": True,
            }
        ]
    )

    tables = {
        "unified_team_match": team_match,
        "unified_team_season": team_season,
        "unified_player_match": player_match,
        "unified_match_shots": shots,
    }

    def table_empty(name: str) -> bool:
        return name not in tables

    def query(sql: str, params: list | None = None) -> pd.DataFrame:
        params = params or []
        sql_low = sql.lower().replace("\n", " ")
        if "unified_team_match" in sql_low:
            if "limit 1" in sql_low and "match_id" in sql_low:
                mid = int(params[0]) if params else 100
                hit = team_match[team_match["match_id"] == mid]
                return hit.head(1)
            mid = int(params[0]) if params else 100
            sub = team_match[team_match["match_id"] == mid]
            if "period" in sql_low:
                sub = sub[sub["period"].astype(str).str.upper() == "ALL"]
            return sub
        if "unified_team_season" in sql_low:
            team_q = str(params[0]).strip("%").lower() if params else ""
            sub = team_season[team_season["team"].str.lower().str.contains(team_q, na=False)]
            if params and len(params) > 1 and "season = ?" in sql_low:
                sub = sub[sub["season"] == params[1]]
            return sub
        if "unified_player_match" in sql_low:
            return player_match.copy()
        if "unified_match_shots" in sql_low:
            return shots.copy()
        return pd.DataFrame()

    monkeypatch.setattr("soccer_server.tools.db.table_empty", table_empty)
    monkeypatch.setattr("soccer_server.tools.db.query", query)
    monkeypatch.setattr(
        "soccer_server.tools.resolve_unified_match_id",
        lambda h, a, league=None, season=None, match_id=None: (
            int(match_id) if match_id is not None else 100
        ),
    )


def test_get_match_lean_shape(mock_unified_tables: None) -> None:
    out = tool_get_match(
        {"home_team": "Home FC", "away_team": "Away FC", "season": "2024-2025"}
    )
    assert out.get("error_code") is None
    assert len(out["team_stats"]) == 2
    assert out["home_score"] == 2


def test_get_team_stats_all_comps(mock_unified_tables: None) -> None:
    out = tool_get_team_stats({"team": "Home FC", "season": "2024-2025"})
    assert out["count"] == 1
    assert out["stats"][0]["league"] == SEASON_TOTAL_LEAGUE
    assert out["stats"][0]["wins"] == 18


def test_compare_teams_subjects(mock_unified_tables: None) -> None:
    with patch("soccer_server.tools._clubelo_team_context", return_value=None):
        out = tool_compare_teams(
            {
                "subjects": [
                    {"team": "Home FC", "season": "2024-2025"},
                    {"team": "Away FC", "season": "2024-2025"},
                ]
            }
        )
    assert len(out["comparisons"]) == 2


def test_get_match_player_stats(mock_unified_tables: None) -> None:
    out = tool_get_match_player_stats(
        {"home_team": "Home FC", "away_team": "Away FC", "season": "2024-2025"}
    )
    assert out["players_returned"] == 1
    assert out["players"][0]["player_name"] == "Test Star"


def test_get_match_shots_player_filter(mock_unified_tables: None) -> None:
    out = tool_get_match_shots(
        {
            "home_team": "Home FC",
            "away_team": "Away FC",
            "season": "2024-2025",
            "player": "Test",
        }
    )
    assert out["shots_returned"] == 1
    assert out["shots"][0]["xg"] == 0.42


def test_get_player_match_stats_requires_window(mock_unified_tables: None) -> None:
    out = tool_get_player_match_stats({"name": "Test Star", "season": "2024-2025"})
    assert out.get("error_code") == "INVALID_PARAM"


def test_get_player_match_stats_with_summary(mock_unified_tables: None) -> None:
    out = tool_get_player_match_stats(
        {
            "name": "Test Star",
            "season": "2024-2025",
            "start_date": "2025-01-01",
            "end_date": "2025-02-01",
            "include_summary": True,
        }
    )
    assert "summary" in out
    assert out["summary"]["goals"] == 1
    assert "matches" in out
