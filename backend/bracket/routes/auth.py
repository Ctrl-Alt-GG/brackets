from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from starlette.requests import Request

from bracket.config import config
from bracket.database import DbSession
from bracket.logic.authentication import (
    authenticate_user,
    end_session,
    is_frontend_request,
    issue_token,
)
from bracket.models.db.user import Token
from bracket.routes.access import CredentialsDependency, reject_cross_site_request
from bracket.utils.errors import unauthorized
from bracket.utils.i18n import gettext
from bracket.utils.logging import log_value, logger
from bracket.utils.rate_limit import (
    enforce_account_lockout,
    get_account_lockout_key,
    get_remote_address,
    rate_limit,
    record_account_failure,
    reset_account_failures,
)
from bracket.utils.security import normalize_email

router = APIRouter(prefix=config.api_prefix)


@router.post(
    "/token",
    response_model=Token,
    dependencies=[Depends(reject_cross_site_request), Depends(rate_limit("10/5minutes"))],
)
async def login_for_access_token(
    request: Request,
    response: Response,
    session: DbSession,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
) -> Token:
    try:
        normalized_email = normalize_email(form_data.username)
    except ValueError:
        normalized_email = form_data.username.strip().lower()

    # Failures are counted per account and client address together. Counting per account alone
    # would let anyone who knows an organizer's email keep them locked out.
    lockout_key = get_account_lockout_key(normalized_email, request)
    await enforce_account_lockout(lockout_key)

    user = await authenticate_user(session, form_data.username, form_data.password)
    if not user:
        retry_after = await record_account_failure(lockout_key)
        logger.info(
            "Security event: failed login attempt for %s from %s",
            log_value(normalized_email),
            log_value(get_remote_address(request)),
        )
        if retry_after is not None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=gettext("Incorrect email or password"),
                headers={"Retry-After": str(retry_after)},
            )
        raise unauthorized(gettext("Incorrect email or password"))

    await reset_account_failures(lockout_key)
    logger.info(
        "Security event: user %s signed in from %s",
        user.id,
        log_value(get_remote_address(request)),
    )
    return issue_token(
        response,
        user.id,
        user.name,
        user.password_hash,
        include_token=not is_frontend_request(request),
    )


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(rate_limit("60/minute"))],
)
async def logout(
    response: Response, session: DbSession, credentials: CredentialsDependency
) -> None:
    """
    Ends the session: its cookie is removed from this browser, and its tokens stop working, also
    for anyone who copied one.
    """
    await end_session(session, credentials, response)
