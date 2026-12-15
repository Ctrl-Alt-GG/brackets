from collections.abc import Sequence

from sqlalchemy import ColumnElement, and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, joinedload

from bracket import orm
from bracket.models.db.match import Match, MatchCreateBody, MatchInsertable, MatchTiming
from bracket.models.enums import TournamentStatus
from bracket.models.results import TeamMatchResult
from bracket.models.schedule import MatchElsewhere
from bracket.sql.stages import MATCH_GAMES, SLOT_TEAM
from bracket.utils.id_types import (
    MatchId,
    PlayerId,
    RoundId,
    StageItemId,
    StageItemInputId,
    TeamId,
    TournamentId,
)
from bracket.utils.types import ensure_utc


def has_result() -> ColumnElement[bool]:
    """The SQL counterpart of is_played, including a confirmed 0-0."""
    return or_(
        orm.Match.stage_item_input1_score != 0,
        orm.Match.stage_item_input2_score != 0,
        orm.Match.scoreless_result,
    )


def match_without_details(entity: orm.Match) -> Match:
    """The result-edit response contains match columns; nested slots belong to stage reads."""
    return Match.model_validate(
        {name: getattr(entity, name) for name in ("id", *MatchInsertable.model_fields)}
    )


async def get_match_with_slots(
    session: AsyncSession, tournament_id: TournamentId, match_id: MatchId
) -> Match | None:
    entity = await session.scalar(
        select(orm.Match)
        .where(orm.Match.id == match_id, orm.Match.tournament_id == tournament_id)
        .options(
            joinedload(orm.Match.stage_item_input1).options(SLOT_TEAM),
            joinedload(orm.Match.stage_item_input2).options(SLOT_TEAM),
            MATCH_GAMES,
        )
        .execution_options(populate_existing=True)
    )
    return Match.model_validate(entity) if entity is not None else None


async def get_published_match(
    session: AsyncSession, tournament_id: TournamentId, match_id: MatchId
) -> Match | None:
    """The match with its slots and games, if it is in a published round of the tournament."""
    match = await get_match_with_slots(session, tournament_id, match_id)
    if match is None:
        return None
    is_draft = await session.scalar(
        select(orm.Round.is_draft).where(orm.Round.id == match.round_id)
    )
    return match if is_draft is False else None


async def get_played_team_results(
    session: AsyncSession, tournament_id: TournamentId
) -> list[TeamMatchResult]:
    """
    The published matches with a result between two teams, in the order they were scheduled.
    Both slots belong to the match's stage item, so a team counts there only.
    """
    input1, input2 = aliased(orm.StageItemInput), aliased(orm.StageItemInput)
    rows = await session.execute(
        select(
            input1.team_id,
            input2.team_id,
            orm.Match.stage_item_input1_score,
            orm.Match.stage_item_input2_score,
        )
        .select_from(orm.Match)
        .join(orm.Round, orm.Round.id == orm.Match.round_id)
        .join(orm.StageItem, orm.StageItem.id == orm.Round.stage_item_id)
        .join(
            input1,
            (input1.id == orm.Match.stage_item_input1_id)
            & (input1.stage_item_id == orm.StageItem.id),
        )
        .join(
            input2,
            (input2.id == orm.Match.stage_item_input2_id)
            & (input2.stage_item_id == orm.StageItem.id),
        )
        .where(
            orm.Match.tournament_id == tournament_id,
            orm.Round.is_draft.is_(False),
            input1.team_id.is_not(None),
            input2.team_id.is_not(None),
            input1.team_id != input2.team_id,
            has_result(),
        )
        .order_by(orm.Match.start_time.asc().nulls_last(), orm.Round.id, orm.Match.id)
    )
    return [
        TeamMatchResult(TeamId(team1), TeamId(team2), score1, score2)
        for team1, team2, score1, score2 in rows
        # The query only selects slots with teams.
        if team1 is not None and team2 is not None
    ]


async def get_matches_elsewhere(
    session: AsyncSession, tournament_id: TournamentId
) -> list[MatchElsewhere]:
    """
    The published matches of other open tournaments that a team of this tournament plays there
    too, or that a player of its lineup plays for some team. A match has a row for each such team
    of it, and one more for each such player.
    """
    our_teams = select(orm.TournamentTeam.team_id).where(
        orm.TournamentTeam.tournament_id == tournament_id
    )
    our_players = select(orm.TournamentPlayer.player_id).where(
        orm.TournamentPlayer.tournament_id == tournament_id
    )
    slot = aliased(orm.StageItemInput)
    their_lineup = aliased(orm.TournamentPlayer)
    rows = await session.execute(
        select(
            orm.Match.id,
            orm.Match.tournament_id,
            orm.Tournament.name,
            orm.Match.start_time,
            orm.Match.duration_minutes + orm.Match.margin_minutes,
            slot.team_id,
            slot.team_id.in_(our_teams),
            their_lineup.player_id,
        )
        .join(orm.Tournament, orm.Tournament.id == orm.Match.tournament_id)
        .join(orm.Round, orm.Round.id == orm.Match.round_id)
        .join(
            slot,
            and_(
                slot.tournament_id == orm.Match.tournament_id,
                slot.id.in_([orm.Match.stage_item_input1_id, orm.Match.stage_item_input2_id]),
            ),
        )
        .outerjoin(
            their_lineup,
            and_(
                their_lineup.tournament_id == orm.Match.tournament_id,
                their_lineup.team_id == slot.team_id,
                their_lineup.player_id.in_(our_players),
            ),
        )
        .where(
            orm.Match.tournament_id != tournament_id,
            orm.Tournament.status == TournamentStatus.OPEN,
            orm.Round.is_draft.is_(False),
            orm.Match.start_time.is_not(None),
            or_(slot.team_id.in_(our_teams), their_lineup.player_id.is_not(None)),
        )
    )
    return [
        MatchElsewhere(
            match_id=MatchId(match_id),
            tournament_id=TournamentId(other_tournament_id),
            tournament_name=tournament_name,
            start_time=ensure_utc(start_time),
            minutes=minutes,
            team_id=TeamId(team_id),
            team_takes_part=team_takes_part,
            player_id=PlayerId(player_id) if player_id is not None else None,
        )
        for (
            match_id,
            other_tournament_id,
            tournament_name,
            start_time,
            minutes,
            team_id,
            team_takes_part,
            player_id,
        ) in rows
        # The query only selects planned matches, and slots with teams.
        if start_time is not None and team_id is not None
    ]


async def sql_delete_match(session: AsyncSession, match_id: MatchId) -> None:
    await session.execute(delete(orm.Match).where(orm.Match.id == match_id))


async def sql_delete_matches(session: AsyncSession, match_ids: Sequence[MatchId]) -> None:
    if match_ids:
        await session.execute(delete(orm.Match).where(orm.Match.id.in_(match_ids)))


async def sql_delete_matches_for_stage_item_id(
    session: AsyncSession, stage_item_id: StageItemId
) -> None:
    await session.execute(
        delete(orm.Match).where(
            orm.Match.round_id.in_(
                select(orm.Round.id).where(orm.Round.stage_item_id == stage_item_id)
            )
        )
    )


async def sql_create_matches(
    session: AsyncSession, tournament_id: TournamentId, matches: Sequence[MatchCreateBody]
) -> list[Match]:
    """Create matches together; knockout callers flush between dependent rounds."""
    entities = [
        orm.Match(
            tournament_id=tournament_id,
            round_id=match.round_id,
            stage_item_input1_id=match.stage_item_input1_id,
            stage_item_input2_id=match.stage_item_input2_id,
            stage_item_input1_winner_from_match_id=match.stage_item_input1_winner_from_match_id,
            stage_item_input2_winner_from_match_id=match.stage_item_input2_winner_from_match_id,
            duration_minutes=match.duration_minutes,
            custom_duration_minutes=match.custom_duration_minutes,
            margin_minutes=match.margin_minutes,
            custom_margin_minutes=match.custom_margin_minutes,
            stage_item_input1_score=0,
            stage_item_input2_score=0,
        )
        for match in matches
    ]
    if not entities:
        return []
    session.add_all(entities)
    await session.flush()
    return [match_without_details(entity) for entity in entities]


async def sql_set_match_timing(
    session: AsyncSession,
    match_id: MatchId,
    custom_duration_minutes: int | None,
    custom_margin_minutes: int | None,
) -> None:
    """A match's own duration and margin, instead of those the planner gives it."""
    await session.execute(
        update(orm.Match)
        .where(orm.Match.id == match_id)
        .values(
            custom_duration_minutes=custom_duration_minutes,
            custom_margin_minutes=custom_margin_minutes,
        )
    )


async def sql_set_input_ids_for_match(
    session: AsyncSession,
    round_id: RoundId,
    match_id: MatchId,
    input_ids: list[StageItemInputId | None],
) -> None:
    """Set a match's competitors. `bracket.logic.evidence` discards what the previous ones had."""
    await session.execute(
        update(orm.Match)
        .where(orm.Match.round_id == round_id, orm.Match.id == match_id)
        .values(stage_item_input1_id=input_ids[0], stage_item_input2_id=input_ids[1])
    )


async def sql_set_input_ids_for_matches(
    session: AsyncSession,
    updates: Sequence[tuple[MatchId, StageItemInputId | None, StageItemInputId | None]],
) -> None:
    """Update competitors for multiple matches in one round trip."""
    if not updates:
        return
    await session.execute(
        update(orm.Match).execution_options(synchronize_session=False),
        [
            {
                "id": match_id,
                "stage_item_input1_id": input1_id,
                "stage_item_input2_id": input2_id,
            }
            for match_id, input1_id, input2_id in updates
        ],
    )


async def sql_add_margin_to_matches(
    session: AsyncSession, match_ids: Sequence[MatchId], default_margin_minutes: int, minutes: int
) -> None:
    """Lengthen or shorten breaks, moving the matches scheduled after them."""
    if not match_ids:
        return
    await session.execute(
        update(orm.Match)
        .where(orm.Match.id.in_(match_ids))
        .values(
            custom_margin_minutes=func.greatest(
                0, func.coalesce(orm.Match.custom_margin_minutes, default_margin_minutes) + minutes
            )
        )
    )


async def sql_update_match_timings(session: AsyncSession, timings: Sequence[MatchTiming]) -> None:
    if not timings:
        return
    await session.execute(
        update(orm.Match),
        [
            {
                "id": timing.match_id,
                "start_time": timing.start_time,
                "duration_minutes": timing.duration_minutes,
                "margin_minutes": timing.margin_minutes,
            }
            for timing in timings
        ],
    )


async def sql_get_match(session: AsyncSession, match_id: MatchId) -> Match:
    entity = await session.get(orm.Match, match_id, populate_existing=True)
    if entity is None:
        raise ValueError("Match not found")
    return match_without_details(entity)
