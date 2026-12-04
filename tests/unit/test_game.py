from datetime import UTC, date, datetime
from unittest.mock import create_autospec

import pytest

from app.core.service.game import Game
from app.domain.errors import DomainError
from app.domain.schemas import Draft
from app.infrastructure.game_api import GameDataService, Snapshot
from app.infrastructure.upstream import normalize

pytestmark = pytest.mark.anyio
PATCH = {"id": 58, "name": "7.38", "date": "2025-02-19T00:00:00Z"}


@pytest.fixture
def rows():
    return [
        {"id": 2, "localized_name": "Axe", "img": "/axe.png?rev=1"},
        {"id": 14, "localized_name": "Pudge", "img": "/pudge.png"},
        {"id": 1, "localized_name": "Anti-Mage"},
    ]


def game_with(resources):
    async def get(resource, ttl, *, mapping=False):
        data = normalize(resource, resources[resource])
        return Snapshot(data=data, fetched_at=datetime(2026, 1, 1, tzinfo=UTC))

    source = create_autospec(GameDataService, instance=True)
    source.get.side_effect = get
    return Game(source)


async def test_b12_unknown_enemy_stops_before_matchups(rows):
    game = game_with({"heroStats": rows})
    with pytest.raises(DomainError) as error:
        await game.recommendations([999])
    assert error.value.status == 422
    assert game.source.get.await_count == 1


async def test_b13_recommendations_order_and_scores(rows):
    game = game_with(
        {
            "heroStats": rows,
            "heroes/2/matchups": [
                {"hero_id": 14, "wins": 1, "games_played": 3},
                {"hero_id": 1, "wins": 3, "games_played": 4},
                {"hero_id": 2, "wins": 0, "games_played": 10},
            ],
        }
    )
    draft = Draft(enemy_hero_ids=[2])
    result = await game.recommendations(draft.enemy_hero_ids)
    assert [r.hero_id for r in result.recommendations] == [14, 1]
    assert [r.score for r in result.recommendations] == pytest.approx([100 / 3, -50])


@pytest.mark.parametrize(
    "first", [[], [{"hero_id": 14, "wins": 4, "games_played": 10}]]
)
async def test_b14_insufficient_matchups(rows, first):
    game = game_with(
        {"heroStats": rows, "heroes/1/matchups": first, "heroes/2/matchups": []}
    )
    with pytest.raises(DomainError) as error:
        await game.recommendations([1, 2])
    assert error.value.status == 503


@pytest.mark.parametrize("query", ["pudge", "PUD", "Pudge"])
def test_b15_search_ignores_case(rows, query):
    assert [(h.id, h.name) for h in Game.catalog(rows, query)] == [(14, "Pudge")]


def test_b16_no_matching_heroes(rows):
    assert Game.catalog(rows, "Invoker") == []


async def test_b23_missing_build_in_available_match():
    game = game_with({"matches/123": {"players": [{"hero_id": 14}]}})
    with pytest.raises(DomainError) as error:
        await game.build(2, 123)
    assert error.value.status == 404


@pytest.mark.parametrize(
    "url",
    [
        pytest.param(None, id="B24-no-url"),
        pytest.param("https://www.dota2.com/news/updates/738", id="B25-source-url"),
    ],
)
async def test_b24_b25_patch_preserves_source_url(url):
    row = PATCH.copy()
    if url is not None:
        row["details_url"] = url
    (patch,) = await game_with({"constants/patch": [row]}).patches()
    assert (patch.version, patch.release_date) == ("7.38", date(2025, 2, 19))
    assert patch.details_url == url


async def test_b28_builds_keep_patch_and_select_requested_hero(rows):
    game = game_with(
        {
            "heroStats": rows,
            "heroes/2/matches": [{"match_id": 100, "patch": 58}],
            "heroes/14/matches": [{"match_id": 200, "patch": 58}],
            "constants/patch": [PATCH],
        }
    )
    result = await game.builds(2)
    assert result["hero_id"] == 2
    assert [build["id"] for build in result["builds"]] == ["2:100"]
    assert result["patch"] == "7.38"


async def test_b30_catalog_normalizes_images_and_names(rows):
    heroes = await game_with({"heroStats": rows}).heroes()
    cdn = "https://cdn.cloudflare.steamstatic.com"
    assert sorted((h.id, h.name, h.image_url) for h in heroes) == [
        (1, "Anti-Mage", None),
        (2, "Axe", cdn + "/axe.png"),
        (14, "Pudge", cdn + "/pudge.png"),
    ]


async def test_b31_build_contains_only_selected_player_events():
    game = game_with(
        {
            "matches/100": {
                "patch": 58,
                "players": [
                    {"hero_id": 14, "purchase_log": [{"key": "other", "time": 0}]},
                    {
                        "hero_id": 2,
                        "purchase_log": [
                            {"key": "boots", "time": 10},
                            {"key": "blink", "time": 400},
                        ],
                        "ability_upgrades_arr": [4, 9, 4],
                    },
                ],
            },
            "constants/ability_ids": {"4": "axe_call", "9": "special_bonus_hp"},
            "constants/patch": [PATCH],
        }
    )
    result = await game.build(2, 100)
    assert (result["id"], result["hero_id"], result["patch"]) == ("2:100", 2, "7.38")
    assert result["items"] == [
        {"id": "boots", "order": 1, "time": 10},
        {"id": "blink", "order": 2, "time": 400},
    ]
    assert [(a["id"], a["order"]) for a in result["abilities"]] == [(4, 1), (4, 3)]
    assert result["talents"] == [{"id": 9, "name": "special_bonus_hp", "order": 2}]


async def test_b11_five_known_enemies_reach_ranking():
    enemies = [1, 2, 3, 4, 5]
    resources = {
        "heroStats": [
            {"id": hero, "localized_name": str(hero)} for hero in [*enemies, 14]
        ]
    }
    for enemy in enemies:
        resources[f"heroes/{enemy}/matchups"] = [
            {"hero_id": 14, "wins": 2, "games_played": 10}
        ]
    draft = Draft(enemy_hero_ids=enemies)
    result = await game_with(resources).recommendations(draft.enemy_hero_ids)
    assert [r.hero_id for r in result.recommendations] == [14]


@pytest.mark.parametrize("second_patch", [59, None])
async def test_build_list_has_no_shared_version_for_mixed_or_unknown_patches(
    rows, second_patch
):
    game = game_with(
        {
            "heroStats": rows,
            "constants/patch": [PATCH],
            "heroes/2/matches": [
                {"match_id": 100, "patch": 58},
                {"match_id": 101, "patch": second_patch},
            ],
        }
    )
    assert (await game.builds(2))["patch"] is None


@pytest.mark.parametrize(
    "consumable",
    [
        "ward_sentry",
        "ward_observer",
        "ward_dispenser",
        "clarity",
        "smoke_of_deceit",
        "dust",
        "blood_grenade",
        "tango",
        "flask",
        "aghanims_shard",
        "ultimate_scepter_2",
    ],
)
async def test_build_keeps_starting_consumables_and_filters_later_purchases(consumable):
    game = game_with(
        {
            "matches/100": {
                "players": [
                    {
                        "hero_id": 2,
                        "purchase_log": [
                            {"key": "tpscroll", "time": -60},
                            {"key": consumable, "time": -45},
                            {"key": "tpscroll", "time": 0},
                            {"key": consumable, "time": 0},
                            {"key": "tpscroll", "time": 1},
                            {"key": consumable, "time": 1},
                            {"key": "boots", "time": 30},
                            {"key": "magic_wand", "time": 60},
                            {"key": "bottle", "time": 90},
                            {"key": "blink", "time": 400},
                        ],
                    }
                ],
            }
        }
    )

    assert (await game.build(2, 100))["items"] == [
        {"id": consumable, "order": 1, "time": -45},
        {"id": consumable, "order": 2, "time": 0},
        {"id": "boots", "order": 3, "time": 30},
        {"id": "magic_wand", "order": 4, "time": 60},
        {"id": "bottle", "order": 5, "time": 90},
        {"id": "blink", "order": 6, "time": 400},
    ]


async def test_build_list_resolves_each_match_patch_and_outcome(rows):
    later = {"id": 59, "name": "7.39", "date": "2025-05-22T13:00:00Z"}
    release = int(datetime.fromisoformat(later["date"]).timestamp())
    game = game_with(
        {
            "heroStats": rows,
            "constants/patch": [PATCH, later],
            "heroes/2/matches": [
                {
                    "match_id": 101,
                    "start_time": release,
                    "player_slot": 129,
                    "radiant_win": False,
                    "radiant": False,
                },
                {
                    "match_id": 100,
                    "start_time": release - 1,
                    "player_slot": 1,
                    "radiant_win": False,
                },
                {"match_id": 99},
            ],
        }
    )
    result = await game.builds(2)
    assert result["patch"] is None
    assert [(row["patch"], row["won"]) for row in result["builds"]] == [
        ("7.39", True),
        ("7.38", False),
        (None, None),
    ]
