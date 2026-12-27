from decimal import Decimal
from typing import Annotated

from pydantic import Field

from bracket.models.db.shared import BaseModelORM, RequestModel
from bracket.utils.id_types import RankingId, TournamentId
from bracket.utils.types import UtcDatetime

# Points rules have at most six decimal places and are stored exactly in PostgreSQL NUMERIC.
MAX_RANKING_POINTS = 1000
RankingPoints = Annotated[
    Decimal, Field(ge=-MAX_RANKING_POINTS, le=MAX_RANKING_POINTS, decimal_places=6)
]


class RankingInsertable(BaseModelORM):
    tournament_id: TournamentId
    win_points: Decimal
    draw_points: Decimal
    loss_points: Decimal
    add_score_points: bool
    position: int


class Ranking(RankingInsertable):
    id: RankingId
    created: UtcDatetime


class RankingBody(RequestModel):
    win_points: RankingPoints
    draw_points: RankingPoints
    loss_points: RankingPoints
    add_score_points: bool
    # Where the ranking goes among the tournament's rankings, 0 being the first: the others move
    # to make room. The first one is the default for new stage items.
    position: int = Field(ge=0)


class RankingCreateBody(RequestModel):
    win_points: RankingPoints = Decimal("1.0")
    draw_points: RankingPoints = Decimal("0.5")
    loss_points: RankingPoints = Decimal("0.0")
    add_score_points: bool = False
