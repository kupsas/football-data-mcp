"""Tests for match-level unified parquet build helpers."""

from __future__ import annotations

import pandas as pd

from collect_data.build.unified_matches import (
    _curate_player_match,
    _standings_from_info,
    _team_long_to_wide,
)


def test_team_long_to_wide_pivots_home_away() -> None:
    raw = pd.DataFrame(
        [
            {
                "match_id": 1,
                "period": "ALL",
                "key": "expectedGoals",
                "homeValue": "1.5",
                "awayValue": "0.8",
                "home_team": "Home FC",
                "away_team": "Away FC",
                "league": "Test League",
                "season": "2024-2025",
            },
            {
                "match_id": 1,
                "period": "ALL",
                "key": "ballPossession",
                "homeValue": "55",
                "awayValue": "45",
                "home_team": "Home FC",
                "away_team": "Away FC",
                "league": "Test League",
                "season": "2024-2025",
            },
        ]
    )
    wide = _team_long_to_wide(raw)
    assert len(wide) == 2
    assert set(wide["team"]) == {"Home FC", "Away FC"}
    assert wide.loc[wide["team"] == "Home FC", "expected_goals"].iloc[0] == 1.5


def test_standings_from_info_points() -> None:
    info = pd.DataFrame(
        [
            {
                "match_id": 1,
                "home_team": "A",
                "away_team": "B",
                "home_score": 2,
                "away_score": 1,
                "league": "L",
                "season": "2024-2025",
            },
            {
                "match_id": 2,
                "home_team": "B",
                "away_team": "A",
                "home_score": 1,
                "away_score": 1,
                "league": "L",
                "season": "2024-2025",
            },
        ]
    )
    st = _standings_from_info(info)
    a = st[st["team"] == "A"].iloc[0]
    assert int(a["wins"]) == 1
    assert int(a["draws"]) == 1
    assert int(a["points"]) == 4


def test_curate_player_drops_cruft() -> None:
    raw = pd.DataFrame(
        [
            {
                "match_id": 1,
                "player_id": 10,
                "player_name": "Test Player",
                "teamName": "Home FC",
                "teamId": 1,
                "is_home": True,
                "position": "F",
                "expectedGoals": 0.42,
                "minutesPlayed": 90,
                "rating": 7.2,
                "firstName": "Test",
                "slug": "test-player",
                "league": "L",
                "season": "2024-2025",
            }
        ]
    )
    info = pd.DataFrame(
        [
            {
                "match_id": 1,
                "home_team": "Home FC",
                "away_team": "Away FC",
                "match_date": "2025-01-01T12:00:00+00:00",
                "round": "10",
                "home_score": 1,
                "away_score": 0,
                "league": "L",
                "season": "2024-2025",
            }
        ]
    )
    out = _curate_player_match(raw, info)
    assert "firstName" not in out.columns
    assert "slug" not in out.columns
    assert out.iloc[0]["match_date"] == "2025-01-01T12:00:00+00:00"
    assert float(out.iloc[0]["xg"]) == 0.4  # rounded 1dp
