from app.domain.schemas import Hero, Recommendation


def rank(
    heroes: list[Hero], opponents: list[int], samples: list[dict[int, tuple[int, int]]]
) -> list[Recommendation]:
    results = []
    for hero in heroes:
        if hero.id in opponents or not all(hero.id in sample for sample in samples):
            continue
        pairs = [sample[hero.id] for sample in samples]
        # wins belongs to the queried opponent. Give each opponent equal weight.
        advantages = [100 * (games - 2 * wins) / games for wins, games in pairs]
        results.append(
            Recommendation(
                hero_id=hero.id,
                hero_name=hero.name,
                score=sum(advantages) / len(pairs),
                sample_size=pairs[0][1] if len(pairs) == 1 else None,
            )
        )
    return sorted(results, key=lambda row: (-row.score, row.hero_id))
