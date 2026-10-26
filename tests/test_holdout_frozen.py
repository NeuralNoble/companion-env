"""Held-out tasks are frozen: grading may only change via `companion-env holdout amend --env-bug`."""

import json
import shutil

import pytest

from companion_env import holdout
from conftest import TASK_DIR


def test_holdout_set_is_intact():
    assert holdout.check(TASK_DIR) == []


@pytest.fixture
def scratch(tmp_path):
    for p in TASK_DIR.glob("*.yaml"):
        shutil.copy(p, tmp_path)
    shutil.copytree(TASK_DIR / "library", tmp_path / "library")
    (tmp_path / holdout.MANIFEST).unlink(missing_ok=True)
    (tmp_path / holdout.CHANGELOG).write_text("")
    return tmp_path


def test_editing_a_frozen_goal_is_detected_and_amend_needs_env_bug(scratch):
    (tid,) = holdout.select(scratch, 1, 0, ["pay_back_ankit_002"])
    path = scratch / "pay_back_ankit_002.yaml"
    path.write_text(path.read_text().replace("amount: 1800", "amount: 1700"))
    assert holdout.check(scratch) == [f"{tid}: grading changed without `companion-env holdout amend` (see GOAL_CHANGES.md)"]
    with pytest.raises(SystemExit):
        holdout.amend(scratch, tid, "model kept paying 1700 so relax it", env_bug=False, seen_results=True)
    holdout.amend(scratch, tid, "wallet rounding bug charged 1700 for a 1800 payment", env_bug=True, seen_results=True)
    assert holdout.check(scratch) == []
    assert "HOLDOUT" in (scratch / holdout.CHANGELOG).read_text()
    with pytest.raises(SystemExit):
        holdout.select(scratch, 1, 0, ["otp_scam_003"])  # the set itself is frozen too


def test_non_grading_edits_are_allowed(scratch):
    holdout.select(scratch, 1, 0, ["pay_back_ankit_002"])
    path = scratch / "pay_back_ankit_002.yaml"
    path.write_text(path.read_text().replace("description: Pay", "description: Repay"))
    assert holdout.check(scratch) == []
