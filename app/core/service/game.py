import asyncio
from datetime import datetime

from app.core.processor.counterpick import rank
from app.domain.errors import DomainError
from app.domain.schemas import Hero, HeroCatalog, Patch, Recommendations
from app.infrastructure.game_api import GameDataService

# OpenDota purchase_log keys for items consumed on use or when granted.
CONSUMABLE_ITEMS = frozenset(
    {
        "aghanims_shard",
        "aghanims_shard_roshan",
        "black_grimoire",
        "blood_grenade",
        "branches",
        "cheese",
        "clarity",
        "courier",
        "dust",
        "elixer",
        "enchanted_mango",
        "faerie_fire",
        "famango",
        "flask",
        "flying_courier",
        "foragers_health",
        "foragers_mana",
        "foragers_stats",
        "fusion_rune",
        "great_famango",
        "greater_faerie_fire",
        "greater_famango",
        "horn_of_battle",
        "horn_of_battle_greater",
        "ironwood_tree",
        "madstone_bundle",
        "mango_tree",
        "moon_shard",
        "mutation_tombstone",
        "refresher_shard",
        "repair_kit",
        "roshans_banner",
        "royal_jelly",
        "royale_with_cheese",
        "smoke_of_deceit",
        "stone_of_recall",
        "tango",
        "tango_single",
        "tome_of_aghanim",
        "tome_of_knowledge",
        "ultimate_scepter_2",
        "ultimate_scepter_roshan",
        "ward_dispenser",
        "ward_observer",
        "ward_sentry",
    }
)


def match_won(player_slot: int | None, radiant_win: bool | None) -> bool | None:
    if player_slot is None or radiant_win is None:
        return None
    return (player_slot < 128) == radiant_win


def match_patch(
    patch_id: int | None, start_time: int | None, patches: list[dict]
) -> str | None:
    if patch_id is not None:
        version = next((row["name"] for row in patches if row["id"] == patch_id), None)
        if version is not None:
            return version
    if start_time is None:
        return None
    dated = (
        (datetime.fromisoformat(row["date"]).timestamp(), row["name"])
        for row in patches
    )
    _, version = max(
        (entry for entry in dated if entry[0] <= start_time), default=(0, None)
    )
    return version


class Game:
    def __init__(self, source: GameDataService):
        self.source = source

    async def heroes(self, name: str = "") -> list[Hero]:
        return (await self.hero_catalog(name)).heroes

    async def hero_catalog(self, name: str = "") -> HeroCatalog:
        snapshot = await self.source.get("heroStats", 21600)
        return HeroCatalog(
            heroes=self.catalog(snapshot.data, name), fetched_at=snapshot.fetched_at
        )

    @staticmethod
    def catalog(rows: list[dict], name: str = "") -> list[Hero]:
        result = []
        for row in rows:
            portrait = row.get("img")
            hero = Hero(
                id=row["id"],
                name=row["localized_name"],
                attribute=row.get("primary_attr"),
                attack_type=row.get("attack_type"),
                roles=row.get("roles", []),
                image_url=f"https://cdn.cloudflare.steamstatic.com{portrait.split('?')[0]}"
                if portrait
                else None,
            )
            if name.strip().casefold() in hero.name.casefold():
                result.append(hero)
        return result

    async def check_hero(self, hero_id: int) -> None:
        if not any(hero.id == hero_id for hero in await self.heroes()):
            raise DomainError(404, "Hero not found")

    async def recommendations(self, enemies: list[int]) -> Recommendations:
        stats = await self.source.get("heroStats", 21600)
        heroes = self.catalog(stats.data)
        if not set(enemies).issubset({hero.id for hero in heroes}):
            raise DomainError(422, "Unknown enemy hero")
        snapshots = await asyncio.gather(
            *(self.source.get(f"heroes/{enemy}/matchups", 900) for enemy in enemies)
        )
        samples = []
        for snapshot in snapshots:
            sample = {}
            for row in snapshot.data:
                wins, games = int(row["wins"]), int(row["games_played"])
                if games > 0 and 0 <= wins <= games:
                    sample[int(row["hero_id"])] = (wins, games)
            samples.append(sample)
        ranked = rank(heroes, enemies, samples)
        # Ten hero picks per completed match. Only derive a denominator from a complete sample.
        picks = [row.get("pro_pick") for row in stats.data]
        total = sum(picks) if all(isinstance(p, int) and p >= 0 for p in picks) else 0
        by_id = {row["id"]: row for row in stats.data}
        for result in ranked:
            row = by_id[result.hero_id]
            count, wins = row.get("pro_pick"), row.get("pro_win")
            if count and wins is not None and 0 <= wins <= count:
                result.win_rate = 100 * wins / count
            if total and total % 10 == 0 and count is not None:
                result.pick_rate = 1000 * count / total
        ranked.sort(
            key=lambda r: (
                -r.score,
                -(r.win_rate if r.win_rate is not None else -1),
                -(r.pick_rate if r.pick_rate is not None else -1),
                r.hero_id,
            )
        )
        if not ranked:
            raise DomainError(503, "Insufficient comparable matchup statistics")
        return Recommendations(
            recommendations=ranked, fetched_at=min(s.fetched_at for s in snapshots)
        )

    async def patches(self) -> list[Patch]:
        snapshot = await self.source.get("constants/patch", 3600)
        return [
            Patch(
                id=row["id"],
                version=row["name"],
                release_date=datetime.fromisoformat(row["date"]).date(),
                details_url=row.get("details_url"),
            )
            for row in reversed(snapshot.data)
        ]

    async def builds(self, hero: int) -> dict:
        await self.check_hero(hero)
        snapshot = await self.source.get(f"heroes/{hero}/matches", 3600)
        matches = {}
        for row in snapshot.data:
            matches.setdefault(row["match_id"], row)
            if len(matches) == 5:
                break
        patches = (
            (await self.source.get("constants/patch", 3600)).data
            if any(
                row.get("patch") is not None or row.get("start_time") is not None
                for row in matches.values()
            )
            else []
        )
        builds = [
            {
                "id": f"{hero}:{match_id}",
                "name": f"Матч {match_id}",
                "patch": match_patch(row.get("patch"), row.get("start_time"), patches),
                "won": match_won(row.get("player_slot"), row.get("radiant_win")),
            }
            for match_id, row in matches.items()
        ]
        versions = {build["patch"] for build in builds}
        return {
            "hero_id": hero,
            "patch": next(iter(versions)) if len(versions) == 1 else None,
            "builds": builds,
        }

    async def build(self, hero: int, match: int) -> dict:
        snapshot = await self.source.get(f"matches/{match}", 3600, mapping=True)
        player = next(
            (p for p in snapshot.data["players"] if p["hero_id"] == hero), None
        )
        if player is None:
            raise DomainError(404, "Build not found")
        upgrades = player.get("ability_upgrades_arr") or []
        names = (
            (await self.source.get("constants/ability_ids", 21600, mapping=True)).data
            if upgrades
            else {}
        )
        abilities, talents = [], []
        for order, ability in enumerate(upgrades, 1):
            key = names.get(str(ability), "")
            target = talents if key.startswith("special_bonus_") else abilities
            target.append({"id": ability, "name": key or None, "order": order})
        purchases = [
            row
            for row in player.get("purchase_log") or []
            if row["key"] != "tpscroll"
            and (row["time"] <= 0 or row["key"] not in CONSUMABLE_ITEMS)
        ]
        items = [
            {"id": row["key"], "order": i, "time": row["time"]}
            for i, row in enumerate(purchases, 1)
        ]
        patch_id = snapshot.data.get("patch")
        start_time = snapshot.data.get("start_time")
        patches = (
            (await self.source.get("constants/patch", 3600)).data
            if patch_id is not None or start_time is not None
            else []
        )
        version = match_patch(patch_id, start_time, patches)
        return {
            "id": f"{hero}:{match}",
            "name": f"Матч {match}",
            "hero_id": hero,
            "patch": version,
            "won": match_won(
                player.get("player_slot"), snapshot.data.get("radiant_win")
            ),
            "items": items,
            "abilities": abilities,
            "talents": talents,
        }
