"""Matches played as series: what existing data becomes, and what a downgrade refuses."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from alembic import command
from bracket import orm
from bracket.models.enums import ScoringMode
from bracket.utils.alembic import get_alembic_config
from tests.migration_tests.migrations_test import restore_baseline

# The migration before series.
BEFORE_SERIES = "f7c2a9e4b1d6"


async def test_existing_results_were_played_as_one_game_scored_per_match(
    migration_engine: AsyncEngine,
) -> None:
    await restore_baseline(migration_engine)
    async with migration_engine.begin() as connection:
        await connection.run_sync(lambda conn: command.upgrade(get_alembic_config(conn), "head"))
        stage_items = (
            await connection.execute(select(orm.StageItem.best_of, orm.StageItem.scoring_mode))
        ).all()
        matches = (
            await connection.execute(
                select(orm.Match.best_of, orm.Match.frozen_best_of, orm.Match.revision)
            )
        ).all()
        revisions = list(await connection.scalars(select(orm.Tournament.results_revision)))

    assert stage_items == [(1, ScoringMode.DIRECT)]
    # The baseline's match has a result: it keeps the length it was played with.
    assert matches == [(None, 1, 0)]
    assert revisions == [0]


async def test_a_downgrade_refuses_games_it_cannot_hold(migration_engine: AsyncEngine) -> None:
    await restore_baseline(migration_engine)
    async with migration_engine.begin() as connection:
        await connection.run_sync(lambda conn: command.upgrade(get_alembic_config(conn), "head"))
        await connection.exec_driver_sql(
            "UPDATE stage_items SET best_of = 3, scoring_mode = 'PER_GAME'"
        )
        await connection.exec_driver_sql(
            "INSERT INTO match_games (tournament_id, match_id, game_number, score1, score2) "
            "VALUES (1, 1, 1, 13, 7)"
        )
    with pytest.raises(RuntimeError, match="confirmed games"):
        async with migration_engine.begin() as connection:
            await connection.run_sync(
                lambda conn: command.downgrade(get_alembic_config(conn), BEFORE_SERIES)
            )
