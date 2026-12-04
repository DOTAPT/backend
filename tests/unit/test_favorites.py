from unittest.mock import create_autospec

import pytest
from app.core.service import favorites
from app.core.service.game import Game

pytestmark = pytest.mark.anyio


async def test_b17_repeated_add_creates_one_link(stored_accounts):
    game = create_autospec(Game, instance=True)
    await favorites.add(stored_accounts, game, 1, 14)
    await favorites.add(stored_accounts, game, 1, 14)
    assert await stored_accounts.repo.favorites(1) == [14]


async def test_b18_remove_without_game_details(stored_accounts):
    await stored_accounts.repo.save_favorite(1, 14)
    await stored_accounts.db.commit()
    assert await stored_accounts.repo.favorites(1) == [14]
    await favorites.remove(stored_accounts, 1, 14)
    assert await stored_accounts.repo.favorites(1) == []


async def test_b32_remove_preserves_other_links(stored_accounts):
    for owner, hero in [(1, 14), (1, 2), (2, 14)]:
        await stored_accounts.repo.save_favorite(owner, hero)
    await stored_accounts.db.commit()
    await favorites.remove(stored_accounts, 1, 14)
    assert await stored_accounts.repo.favorites(1) == [2]
    assert await stored_accounts.repo.favorites(2) == [14]
