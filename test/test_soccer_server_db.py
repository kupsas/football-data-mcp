"""Tests for DuckDB layer and new MCP tools."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from soccer_server import db
from soccer_server.registry import TOOLS
from soccer_server.tools import (
    tool_data_status,
    tool_get_player,
    tool_get_player_match_stats,
)


@pytest.fixture(scope="module")
def duckdb_ready() -> None:
    """Initialize DuckDB once for the module if local data exists."""
    db.init_db(force=True)


def test_init_db_registers_unified(duckdb_ready: None) -> None:
    n = db.query_scalar("SELECT count(*) FROM unified_prepared")
    assert n is not None
    assert int(n) >= 0


def test_player_match_stats_salah(duckdb_ready: None) -> None:
    if db.table_empty("unified_player_match"):
        pytest.skip("No unified player match data")
    out = tool_get_player_match_stats(
        {
            "name": "Mohamed Salah",
            "season": "2024-2025",
            "start_date": "2024-08-01",
            "end_date": "2025-06-30",
            "limit": 5,
        }
    )
    assert "matches" in out or "summary" in out
    assert out.get("error_code") is None


@patch("soccer_server.tools.get_backend")
@patch("soccer_server.tools.get_unified")
def test_tool_data_status_includes_duckdb_fields(
    mock_get_unified: MagicMock,
    mock_get_backend: MagicMock,
) -> None:
    class _FakeBackend:
        def list_raw_glob(self, pattern: str) -> list[str]:
            return []

        def exists_rel(self, rel_path: str) -> bool:
            return False

    mock_get_backend.return_value = _FakeBackend()
    mock_get_unified.return_value = pd.DataFrame(
        {
            "season": ["2023-24"],
            "league": ["EPL"],
            "goals": [1],
            "player": ["A"],
            "team": ["B"],
            "_player_lower": ["a"],
            "_team_lower": ["b"],
        }
    )
    with patch("soccer_server.tools.db.query_scalar", return_value=0):
        result = tool_data_status({})
    assert result["status"] == "OK"
    assert result.get("query_engine") == "duckdb"
    assert "analytics_views" in result


def test_registry_has_match_tools() -> None:
    for name in (
        "get_player_match_stats",
        "get_match",
        "get_match_player_stats",
        "get_match_shots",
        "get_team_stats",
        "compare_teams",
        "get_eafc_player_attributes",
    ):
        assert name in TOOLS
        assert callable(TOOLS[name]["fn"])


@patch("soccer_server.tools.get_unified")
def test_get_player_collapsed_single_row(mock_get_unified: MagicMock) -> None:
    mock_get_unified.return_value = pd.DataFrame(
        {
            "player": ["Test Player"],
            "team": ["FC"],
            "league": ["All Competitions"],
            "season": ["2024-2025"],
            "pos": ["F S"],
            "goals": [10],
            "assists": [2],
            "xg": [8.0],
            "minutes": [2000],
            "games": [30],
            "_player_lower": ["test player"],
            "_team_lower": ["fc"],
        }
    )
    out = tool_get_player({"name": "Test"})
    assert out["count"] == 1
    assert out["players"][0]["player"] == "Test Player"
    assert "clubelo_rank" not in out["players"][0]
