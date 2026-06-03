"""Offline tests for SofaScore match-metadata collector (fixture list only)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd

from collect_data.collectors.sofascore_match_info import (
    _round_label,
    _score_current,
    _sofascore_match_info_fully_done,
    _sofascore_match_info_row,
    collect_sofascore_match_info,
)
from collect_data.config import SEASONS


def test_score_current_from_dict() -> None:
    assert _score_current({"current": 2, "display": 2}) == 2
    assert _score_current(None) is None


def test_round_label_from_round_info() -> None:
    m = {"roundInfo": {"round": 12, "name": "Round 12"}}
    assert _round_label(m) == "12"


def test_sofascore_match_info_row_shapes_columns() -> None:
    m = {
        "id": 99,
        "homeTeam": {"name": "Home FC"},
        "awayTeam": {"name": "Away FC"},
        "startTimestamp": 1_700_000_000,
        "homeScore": {"current": 3},
        "awayScore": {"current": 1},
        "roundInfo": {"round": 5},
        "status": {"type": "finished"},
    }
    row = _sofascore_match_info_row(m, "England Premier League", "2024-2025")
    assert row["match_id"] == 99
    assert row["home_team"] == "Home FC"
    assert row["home_score"] == 3
    assert row["round"] == "5"
    assert row["match_date"] is not None


def test_metadata_fully_done_skips_current_season(tmp_path: Path) -> None:
    p_info = tmp_path / "sofascore_match_info__X.parquet"
    p_info.write_bytes(b"")
    assert not _sofascore_match_info_fully_done(False, p_info, season=SEASONS[0])


@patch("collect_data.collectors.sofascore_match_info.save_raw")
@patch("collect_data.collectors.sofascore_match_info._ss_retry")
def test_collect_writes_finished_matches_only(
    mock_retry,
    mock_save_raw,
    tmp_path: Path,
    monkeypatch,
) -> None:
    from types import ModuleType
    import sys

    monkeypatch.setattr(
        "collect_data.collectors.sofascore_match_info.RAW_DIR",
        tmp_path,
    )
    scraperfc = ModuleType("ScraperFC")
    utils = ModuleType("ScraperFC.utils")
    utils.get_module_comps = MagicMock(return_value={"England Premier League": {}})
    scraperfc.Sofascore = MagicMock(return_value=MagicMock())
    monkeypatch.setitem(sys.modules, "ScraperFC", scraperfc)
    monkeypatch.setitem(sys.modules, "ScraperFC.utils", utils)

    mock_retry.side_effect = [
        {"24/25": 12345},
        [
            {
                "id": 1,
                "homeTeam": {"name": "A"},
                "awayTeam": {"name": "B"},
                "startTimestamp": 1_700_000_000,
                "homeScore": {"current": 1},
                "awayScore": {"current": 0},
                "status": {"type": "finished"},
            },
            {
                "id": 2,
                "homeTeam": {"name": "C"},
                "awayTeam": {"name": "D"},
                "status": {"type": "notstarted"},
            },
        ],
    ]

    collect_sofascore_match_info(
        leagues=["England Premier League"],
        seasons=["2024-2025"],
        force=True,
    )

    assert mock_save_raw.called
    df = mock_save_raw.call_args[0][0]
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 1
    assert int(df.iloc[0]["match_id"]) == 1
