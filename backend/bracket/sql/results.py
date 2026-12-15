"""
Matches' official results as stored: their scores and games, the history of their changes, and the
revisions that tell competing edits apart.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Self

from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from bracket import orm
from bracket.models.db.match import MatchGame, MatchResultChangeRecord
from bracket.models.enums import ResultChange
from bracket.utils.id_types import MatchId, TournamentId, UserId
from bracket.utils.types import ensure_utc

# Where a command's transaction keeps who acts, for the history of the changes it makes.
_ACTOR = "actor_user_id"


def set_actor(session: AsyncSession, user_id: UserId) -> None:
    """Record changes of this transaction as made by this user."""
    session.info[_ACTOR] = user_id


def get_actor(session: AsyncSession) -> UserId | None:
    actor: UserId | None = session.info.get(_ACTOR)
    return actor


@dataclass(frozen=True, slots=True)
class OfficialScore:
    """A game's or a match's score in a history entry."""

    score1: int
    score2: int
    map_name: str | None = None

    @classmethod
    def of(cls, game: MatchGame) -> Self:
        return cls(game.score1, game.score2, game.map_name)


@dataclass(frozen=True, slots=True)
class ResultChangeEntry:
    """One entry of a match's correction history."""

    match_id: MatchId
    change: ResultChange
    before: OfficialScore | None
    after: OfficialScore | None
    # `None` for the match's own score.
    game_number: int | None = None
    reason: str | None = None

    @classmethod
    def game_voided(cls, match_id: MatchId, game: MatchGame) -> Self:
        """A confirmed game that stops counting."""
        return cls(
            match_id=match_id,
            change=ResultChange.GAME_VOIDED,
            game_number=game.game_number,
            before=OfficialScore.of(game),
            after=None,
        )


async def sql_record_result_changes(
    session: AsyncSession, tournament_id: TournamentId, entries: Sequence[ResultChangeEntry]
) -> None:
    if not entries:
        return
    user_id = get_actor(session)
    await session.execute(
        insert(orm.MatchResultChange),
        [
            {
                "tournament_id": tournament_id,
                "match_id": entry.match_id,
                "game_number": entry.game_number,
                "change": entry.change,
                "reason": entry.reason,
                "user_id": user_id,
                "before_score1": entry.before.score1 if entry.before else None,
                "before_score2": entry.before.score2 if entry.before else None,
                "before_map_name": entry.before.map_name if entry.before else None,
                "after_score1": entry.after.score1 if entry.after else None,
                "after_score2": entry.after.score2 if entry.after else None,
                "after_map_name": entry.after.map_name if entry.after else None,
            }
            for entry in entries
        ],
    )


async def sql_save_game(
    session: AsyncSession,
    tournament_id: TournamentId,
    match_id: MatchId,
    game_number: int,
    score: OfficialScore,
) -> None:
    """Confirm a game, or correct the one with its number."""
    statement = pg_insert(orm.MatchGame).values(
        tournament_id=tournament_id,
        match_id=match_id,
        game_number=game_number,
        score1=score.score1,
        score2=score.score2,
        map_name=score.map_name,
    )
    await session.execute(
        statement.on_conflict_do_update(
            constraint="uq_match_games_match_id_game_number",
            set_={
                "score1": statement.excluded.score1,
                "score2": statement.excluded.score2,
                "map_name": statement.excluded.map_name,
            },
        )
    )


async def sql_delete_games(
    session: AsyncSession, match_id: MatchId, game_numbers: Collection[int]
) -> None:
    if game_numbers:
        await session.execute(
            delete(orm.MatchGame).where(
                orm.MatchGame.match_id == match_id,
                orm.MatchGame.game_number.in_(game_numbers),
            )
        )


async def sql_delete_games_for_matches(
    session: AsyncSession, match_ids: Collection[MatchId]
) -> None:
    """Delete all confirmed games belonging to any of `match_ids` in a single query."""
    if match_ids:
        await session.execute(delete(orm.MatchGame).where(orm.MatchGame.match_id.in_(match_ids)))


async def sql_set_match_result(
    session: AsyncSession,
    match_id: MatchId,
    score1: int,
    score2: int,
    *,
    scoreless_result: bool,
) -> None:
    await session.execute(
        update(orm.Match)
        .where(orm.Match.id == match_id)
        .values(
            stage_item_input1_score=score1,
            stage_item_input2_score=score2,
            scoreless_result=scoreless_result,
        )
    )


async def sql_reset_match_results(session: AsyncSession, match_ids: Collection[MatchId]) -> None:
    """Clear stored results on all `match_ids` in a single query."""
    if match_ids:
        await session.execute(
            update(orm.Match)
            .where(orm.Match.id.in_(match_ids))
            .values(
                stage_item_input1_score=0,
                stage_item_input2_score=0,
                scoreless_result=False,
            )
        )


async def get_match_result_changes(
    session: AsyncSession, tournament_id: TournamentId, match_id: MatchId
) -> list[MatchResultChangeRecord]:
    """Correction history for one match, newest entry first."""
    rows = await session.execute(
        select(orm.MatchResultChange, orm.User.name)
        .outerjoin(orm.User, orm.User.id == orm.MatchResultChange.user_id)
        .where(
            orm.MatchResultChange.tournament_id == tournament_id,
            orm.MatchResultChange.match_id == match_id,
        )
        .order_by(orm.MatchResultChange.created.desc(), orm.MatchResultChange.id.desc())
    )
    return [
        MatchResultChangeRecord(
            id=change.id,
            match_id=MatchId(change.match_id),
            game_number=change.game_number,
            change=change.change,
            reason=change.reason,
            user_name=user_name,
            created=ensure_utc(change.created),
            before_score1=change.before_score1,
            before_score2=change.before_score2,
            before_map_name=change.before_map_name,
            after_score1=change.after_score1,
            after_score2=change.after_score2,
            after_map_name=change.after_map_name,
        )
        for change, user_name in rows
    ]


async def sql_store_result(
    session: AsyncSession,
    match_id: MatchId,
    score1: int,
    score2: int,
    *,
    scoreless_result: bool,
    frozen_best_of: int | None,
) -> int:
    """Store a match's new result and the length it keeps. Returns its new revision."""
    revision = await session.scalar(
        update(orm.Match)
        .where(orm.Match.id == match_id)
        .values(
            stage_item_input1_score=score1,
            stage_item_input2_score=score2,
            scoreless_result=scoreless_result,
            frozen_best_of=frozen_best_of,
            revision=orm.Match.revision + 1,
        )
        .returning(orm.Match.revision)
        .execution_options(synchronize_session=False)
    )
    assert revision is not None
    return revision


async def sql_set_series_lengths(
    session: AsyncSession, match_id: MatchId, *, best_of: int | None, frozen_best_of: int | None
) -> None:
    await session.execute(
        update(orm.Match)
        .where(orm.Match.id == match_id)
        .values(best_of=best_of, frozen_best_of=frozen_best_of)
    )


async def sql_advance_match_revisions(
    session: AsyncSession, match_ids: Collection[MatchId]
) -> dict[MatchId, int]:
    """Count a change of these matches' results. Returns their new revisions."""
    if not match_ids:
        return {}
    rows = await session.execute(
        update(orm.Match)
        .where(orm.Match.id.in_(match_ids))
        .values(revision=orm.Match.revision + 1)
        .returning(orm.Match.id, orm.Match.revision)
        .execution_options(synchronize_session=False)
    )
    return {MatchId(match_id): revision for match_id, revision in rows}


# The tournaments whose results revision a transaction advanced already.
_ADVANCED = "advanced_results_revisions"


async def advance_results_revision(session: AsyncSession, tournament_id: TournamentId) -> None:
    """
    Note that what the tournament's public statistics show may have changed: its scores, games,
    their statistics or which rounds are published. Readers compare revisions between
    transactions, so one advance per transaction is enough.
    """
    advanced: set[TournamentId] = session.info.setdefault(_ADVANCED, set())
    if tournament_id in advanced:
        return
    await session.execute(
        update(orm.Tournament)
        .where(orm.Tournament.id == tournament_id)
        .values(results_revision=orm.Tournament.results_revision + 1)
        .execution_options(synchronize_session=False)
    )
    advanced.add(tournament_id)


async def get_results_revision(session: AsyncSession, tournament_id: TournamentId) -> int | None:
    """`None` for a tournament that doesn't exist."""
    return await session.scalar(
        select(orm.Tournament.results_revision).where(orm.Tournament.id == tournament_id)
    )
