from bracket.models.db.shared import BaseModelORM, RequestModel
from bracket.utils.id_types import RoundId, StageItemId
from bracket.utils.pydantic import Name
from bracket.utils.types import UtcDatetime


class RoundInsertable(BaseModelORM):
    created: UtcDatetime
    stage_item_id: StageItemId
    is_draft: bool
    name: str


class Round(RoundInsertable):
    id: RoundId


class RoundUpdateBody(RequestModel):
    name: Name
    is_draft: bool


class RoundCreateBody(RequestModel):
    name: Name | None = None
    stage_item_id: StageItemId
