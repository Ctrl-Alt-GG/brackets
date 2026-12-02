"""A tournament's MatchZy settings, and the key its game servers send statistics with."""

from dataclasses import replace

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from bracket.logic.matchzy import credentials
from bracket.logic.matchzy.configs import server_base_url
from bracket.logic.matchzy.credentials import ServerCredentials
from bracket.models.db.matchzy import MatchZyServerKey, MatchZySettings, MatchZySettingsBody
from bracket.sql.matchzy import StoredSettings, get_settings, sql_save_settings
from bracket.utils.i18n import gettext
from bracket.utils.id_types import TournamentId
from bracket.utils.types import assert_some


async def get_matchzy_settings(
    session: AsyncSession, tournament_id: TournamentId
) -> MatchZySettings:
    return MatchZySettings.model_validate(await get_settings(session, tournament_id))


async def save_matchzy_settings(
    session: AsyncSession, tournament_id: TournamentId, body: MatchZySettingsBody
) -> MatchZySettings:
    """
    Save the settings, and enable MatchZy. Enabling issues new credentials: none of those from
    before it was disabled work again. Configs issued before keep their settings.
    """
    generation = (await get_settings(session, tournament_id)).key_generation
    if generation is None:
        credentials.check_configured()
        generation = credentials.new_generation()
    settings = StoredSettings(
        tournament_id=tournament_id, key_generation=generation, **body.model_dump()
    )
    await sql_save_settings(session, settings)
    return MatchZySettings.model_validate(settings)


async def disable_matchzy(session: AsyncSession, tournament_id: TournamentId) -> None:
    """
    Revoke every credential of the tournament's servers: they can neither load configs nor send
    statistics. The settings, configs and statistics stay.
    """
    settings = await get_settings(session, tournament_id)
    if settings.enabled:
        await sql_save_settings(session, replace(settings, key_generation=None))


def _check_enabled(settings: StoredSettings) -> None:
    if not settings.enabled:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            gettext("Enable MatchZy in the tournament's settings first."),
        )
    credentials.check_configured()


def _server_key(settings: StoredSettings) -> MatchZyServerKey:
    """The upload key of an enabled tournament's servers, and where they send files with it."""
    return MatchZyServerKey(
        key=assert_some(ServerCredentials.of(settings)).upload_key,
        upload_url=f"{server_base_url()}/tournaments/{settings.tournament_id}/matchzy/stats",
    )


async def reveal_server_key(session: AsyncSession, tournament_id: TournamentId) -> MatchZyServerKey:
    settings = await get_settings(session, tournament_id)
    _check_enabled(settings)
    return _server_key(settings)


async def rotate_server_key(session: AsyncSession, tournament_id: TournamentId) -> MatchZyServerKey:
    """
    Replace every credential of the tournament's servers: the upload key and the read tokens of
    the configs. Commands copied before stop working, so current configs are loaded with a newly
    copied command.
    """
    settings = await get_settings(session, tournament_id)
    _check_enabled(settings)
    rotated = replace(settings, key_generation=credentials.new_generation())
    await sql_save_settings(session, rotated)
    return _server_key(rotated)
