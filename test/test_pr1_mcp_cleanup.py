"""PR1: curated outputs, tool removals, position config, per-subject compare."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pandas as pd

from collect_data.config import SEASON_TOTAL_LEAGUE
from soccer_server.data_loading import (
    collapse_player_results,
    suggest_similar_players,
)
from soccer_server.output_schema import serialize_player_row
from soccer_server.position_config import headline_stats, resolve_position
from soccer_server.registry import TOOLS
from soccer_server.tools import (
    tool_compare_players,
    tool_get_eafc_player_attributes,
    tool_get_player,
    tool_scout_position,
)


def _mock_unified_frame() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "player": "Test Star",
                "team": "FC A",
                "league": "England Premier League",
                "season": "2024-2025",
                "pos": "F S",
                "goals": 10,
                "assists": 5,
                "xg": 8.33,
                "npxg": 7.0,
                "xg_chain": 12.0,
                "eafc_overall_rating": 85,
                "eafc_pace": 90,
                "sofascore_rating": 7.55,
                "minutes": 2000,
                "understat_id": 1,
                "xg_source": "understat",
                "_player_lower": "test star",
                "_team_lower": "fc a",
            },
            {
                "player": "Test Star",
                "team": "FC A",
                "league": SEASON_TOTAL_LEAGUE,
                "season": "2024-2025",
                "pos": "F S",
                "goals": 15,
                "assists": 7,
                "xg": 12.11,
                "npxg": 9.0,
                "sofascore_rating": 7.6,
                "minutes": 2800,
                "_player_lower": "test star",
                "_team_lower": "fc a",
            },
        ]
    )


def test_removed_tools_not_in_registry() -> None:
    for name in (
        "find_similar_players",
        "get_league_table",
        "get_club_elo",
        "data_status",
        "get_player_form",
        "search_matches",
        "get_sofascore_match",
        "get_player_history",
        "get_player_match_log",
        "get_player_shot_map",
    ):
        assert name not in TOOLS


def test_registry_has_pr1_tools() -> None:
    assert "get_eafc_player_attributes" in TOOLS
    assert len(TOOLS) == 10


def test_collapse_all_competitions() -> None:
    df = _mock_unified_frame()
    out = collapse_player_results(df, breakdown=False)
    assert len(out) == 1
    assert out.iloc[0]["league"] == SEASON_TOTAL_LEAGUE


def test_collapse_breakdown() -> None:
    df = _mock_unified_frame()
    out = collapse_player_results(df, breakdown=True)
    assert len(out) == 2


def test_serialize_player_row_strips_eafc_and_understat() -> None:
    row = _mock_unified_frame().iloc[0]
    d = serialize_player_row(row)
    assert "eafc_overall_rating" not in d
    assert "npxg" not in d
    assert "xg_chain" not in d
    assert "understat_id" not in d
    assert d["xg"] == 8.3  # 1 dp


def test_suggest_similar_players_includes_team() -> None:
    df = _mock_unified_frame()
    hits = suggest_similar_players(df, "Test", n=3)
    assert hits
    assert "name" in hits[0]
    assert "team" in hits[0]


def test_resolve_position_aliases() -> None:
    assert resolve_position("forward") == "F"
    assert resolve_position("GK") == "GK"
    assert resolve_position("midfielder") == "M"


@patch("soccer_server.tools.get_unified")
def test_get_player_collapsed(mock_get: MagicMock) -> None:
    mock_get.return_value = _mock_unified_frame()
    out = tool_get_player({"name": "Test Star", "season": "2024-2025"})
    assert out["count"] == 1
    assert "eafc_" not in "".join(out["players"][0].keys())
    assert "npxg" not in out["players"][0]


@patch("soccer_server.tools.get_unified")
def test_get_player_breakdown(mock_get: MagicMock) -> None:
    mock_get.return_value = _mock_unified_frame()
    out = tool_get_player({"name": "Test Star", "season": "2024-2025", "breakdown": True})
    assert out["count"] == 2


@patch("soccer_server.tools.get_unified")
def test_scout_position_forwards_alias(mock_get: MagicMock) -> None:
    mock_get.return_value = _mock_unified_frame()
    out = tool_scout_position(
        {"position": "forward", "league": "England Premier League", "season": "2024-2025"}
    )
    assert out["position"] == "F"
    assert "npxg" not in out["players"][0]


@patch("soccer_server.tools.get_unified")
def test_compare_players_subjects(mock_get: MagicMock) -> None:
    mock_get.return_value = _mock_unified_frame()
    out = tool_compare_players(
        {
            "subjects": [
                {"name": "Test Star", "season": "2024-2025"},
                {"name": "Test Star", "season": "2024-2025"},
            ]
        }
    )
    assert len(out["comparisons"]) == 2
    assert "goals" in out["comparisons"][0]
    assert "npxg" not in out["comparisons"][0]


@patch("soccer_server.tools.get_unified")
def test_eafc_tool(mock_get: MagicMock) -> None:
    mock_get.return_value = _mock_unified_frame()
    out = tool_get_eafc_player_attributes({"name": "Test Star"})
    assert "attributes" in out
    assert out["attributes"]["identity"]["overall_rating"] == 85


def test_headline_stats_union() -> None:
    cols = headline_stats(["F", "M"])
    assert "goals" in cols
    assert "xg" in cols
    assert "key_passes" in cols
    assert "tackles_won" in cols
