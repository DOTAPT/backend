import pytest
from app.domain.schemas import Draft
from pydantic import ValidationError


@pytest.mark.parametrize(
    "hero_ids",
    [
        pytest.param([1], id="one-hero"),
        pytest.param([1, 2, 3, 4, 5], id="five-heroes"),
    ],
)
def test_draft_accepts_valid_composition(hero_ids):
    """Б11: схема принимает допустимый размер и сохраняет порядок ID."""
    draft = Draft(enemy_hero_ids=hero_ids)

    assert draft.enemy_hero_ids == hero_ids


@pytest.mark.parametrize(
    "hero_ids,error_type",
    [
        pytest.param([], "too_short", id="empty"),
        pytest.param([1, 2, 3, 4, 5, 6], "too_long", id="six-heroes"),
        pytest.param([1, 1], "value_error", id="duplicate"),
        pytest.param([0], "greater_than", id="nonpositive-id"),
    ],
)
def test_draft_rejects_invalid_composition(hero_ids, error_type):
    """Б12 (часть): размер, повторы и неположительные ID отклоняются."""
    with pytest.raises(ValidationError) as exc:
        Draft(enemy_hero_ids=hero_ids)

    assert exc.value.errors()[0]["type"] == error_type
