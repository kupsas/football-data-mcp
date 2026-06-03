"""
Regression tests for Understat match-pack "fully done" detection in collect_data.

Mid-run checkpoint flushes write shots and rosters parquets; the collector must not
treat that state as a finished season.
"""

from __future__ import annotations

from pathlib import Path

import collect_data as cd


def _touch(p: Path) -> None:
    p.write_bytes(b"")


def test_understat_pack_not_done_when_checkpoint_exists(tmp_path: Path) -> None:
    p_shots = tmp_path / "understat_match_shots__X.parquet"
    p_rosters = tmp_path / "understat_rosters__X.parquet"
    p_ckpt = tmp_path / "understat_match_checkpoint__X.json"
    _touch(p_shots)
    _touch(p_rosters)
    p_ckpt.write_text('{"done_ids": [1, 2, 3]}', encoding="utf-8")

    assert not cd._understat_match_pack_fully_done(
        False, p_shots, p_rosters, p_ckpt, season="2024-2025"
    )


def test_understat_pack_done_when_parquets_and_no_checkpoint(tmp_path: Path) -> None:
    p_shots = tmp_path / "understat_match_shots__X.parquet"
    p_rosters = tmp_path / "understat_rosters__X.parquet"
    p_ckpt = tmp_path / "understat_match_checkpoint__X.json"
    _touch(p_shots)
    _touch(p_rosters)

    assert cd._understat_match_pack_fully_done(
        False, p_shots, p_rosters, p_ckpt, season="2024-2025"
    )


def test_understat_current_season_never_fully_done(tmp_path: Path) -> None:
    p_shots = tmp_path / "understat_match_shots__X.parquet"
    p_rosters = tmp_path / "understat_rosters__X.parquet"
    p_ckpt = tmp_path / "understat_match_checkpoint__X.json"
    _touch(p_shots)
    _touch(p_rosters)

    assert not cd._understat_match_pack_fully_done(
        False, p_shots, p_rosters, p_ckpt, season=cd.SEASONS[0]
    )


def test_understat_force_never_considers_pack_done(tmp_path: Path) -> None:
    p_shots = tmp_path / "understat_match_shots__X.parquet"
    p_rosters = tmp_path / "understat_rosters__X.parquet"
    p_ckpt = tmp_path / "understat_match_checkpoint__X.json"
    _touch(p_shots)
    _touch(p_rosters)

    assert not cd._understat_match_pack_fully_done(
        True, p_shots, p_rosters, p_ckpt, season="2024-2025"
    )
