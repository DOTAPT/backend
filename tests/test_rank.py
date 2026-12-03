from app.core.processor.counterpick import rank
from app.domain.schemas import Hero


def test_ranking_excludes_enemies_and_requires_full_coverage():
    heroes = [Hero(id=i, name=str(i)) for i in range(1, 6)]
    rows = rank(
        heroes, [1, 2], [{3: (4, 10), 4: (7, 10), 5: (1, 2)}, {3: (5, 10), 4: (6, 10)}]
    )
    assert [(row.hero_id, round(row.score)) for row in rows] == [(3, 10), (4, -30)]
