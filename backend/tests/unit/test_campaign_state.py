import itertools

import pytest

from app.models.enums import CampaignStatus as S
from app.services.campaign_state import TRANSITIONS, can_transition

ALLOWED = {
    (S.DRAFT, S.SCHEDULED),
    (S.DRAFT, S.RUNNING),
    (S.DRAFT, S.CANCELLED),
    (S.SCHEDULED, S.RUNNING),
    (S.SCHEDULED, S.PAUSED),
    (S.SCHEDULED, S.CANCELLED),
    (S.RUNNING, S.PAUSED),
    (S.RUNNING, S.COMPLETED),
    (S.RUNNING, S.CANCELLED),
    (S.PAUSED, S.RUNNING),
    (S.PAUSED, S.CANCELLED),
}


@pytest.mark.parametrize(("current", "target"), list(itertools.product(S, S)))
def test_transition_matrix(current: S, target: S) -> None:
    assert can_transition(current, target) is ((current, target) in ALLOWED)


def test_every_status_has_an_entry_and_final_states_are_terminal() -> None:
    assert set(TRANSITIONS) == set(S)
    assert TRANSITIONS[S.COMPLETED] == frozenset() and TRANSITIONS[S.CANCELLED] == frozenset()
