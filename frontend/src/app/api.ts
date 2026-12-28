import { getI18n } from 'react-i18next';

import { client } from '../openapi/client.gen';
import * as OpenApi from '../openapi';
import { syncClock } from './clock';
import { ApiError, getResponseStatus } from './errors';
import { readSession } from './hooks';
import type { Session, TournamentBundle } from './types';
import { getApiBaseUrl, isNumericIdentifier } from './urls';

export const TOURNAMENT_BUNDLE_QUERY_KEY = ['tournament-bundle'];

/**
 * How long a read may take. A connection that stays open without an answer would otherwise keep a
 * page loading, or its refresh pending, until the browser gives up.
 */
export const READ_TIMEOUT_MS = 30_000;

/** Their 401 says that the credentials typed in are wrong, not that a session ended. */
const CREDENTIAL_SUBMISSIONS = new Set(['/api/token', '/api/users/register']);

/** The session marker active when each outgoing `Request` was created. */
const requestSessions = new WeakMap<Request, number | null>();

let unauthorizedHandler: (() => void) | null = null;

/**
 * Called once when a request of the current session is refused because that session ended.
 * Returns a function that removes the handler again.
 */
export function setUnauthorizedHandler(handler: () => void) {
  unauthorizedHandler = handler;
  return () => {
    if (unauthorizedHandler === handler) unauthorizedHandler = null;
  };
}

function sessionMarker(session: Session) {
  // Sessions remembered by an earlier version of the page have no start time.
  return session == null ? null : (session.started ?? 0);
}

export function configureApiClient() {
  let expiredLogout: AbortController | undefined;

  // Only the API can remove the HttpOnly cookie. Recovery needn't wait for it.
  function clearExpiredCookie() {
    expiredLogout = new AbortController();
    OpenApi.logoutApiLogoutPost({ signal: expiredLogout.signal }).catch(() => {});
  }

  client.setConfig({
    baseUrl: getApiBaseUrl(),
    // The session is an HttpOnly cookie. Requests to the page's own origin always carry it; this
    // also sends it to an API on another origin of the same site.
    credentials: 'include',
    // The API refuses changes signed in with the cookie unless they carry this header, which other
    // sites can't add (CSRF protection).
    headers: { 'X-Requested-With': 'XMLHttpRequest' },
  });

  client.interceptors.request.use((request) => {
    // Reads give up eventually, so that the page can offer to try again. Changes don't: one that
    // takes long can still be saved, so the page mustn't report it as failed.
    const next =
      request.method === 'GET'
        ? new Request(request, {
            signal: AbortSignal.any([request.signal, AbortSignal.timeout(READ_TIMEOUT_MS)]),
          })
        : request;
    // The API writes its messages in the language of the page.
    const language = getI18n().resolvedLanguage;
    if (language) next.headers.set('Accept-Language', language);
    if (CREDENTIAL_SUBMISSIONS.has(new URL(next.url).pathname)) {
      // A late Set-Cookie from the old logout could erase the new session.
      expiredLogout?.abort();
    } else {
      requestSessions.set(next, sessionMarker(readSession()));
    }
    return next;
  });

  client.interceptors.response.use((response) => {
    syncClock(response.headers.get('Date'));
    return response;
  });

  client.interceptors.error.use((error, response, request) => {
    if (response) {
      syncClock(response.headers.get('Date'));
      const refusedSession =
        response.status === 401 && request ? requestSessions.get(request) : null;
      // A late refusal from a previous session must neither sign the organizer out again
      // nor show a second error for an expiry the page already handled.
      if (refusedSession != null && refusedSession === sessionMarker(readSession())) {
        unauthorizedHandler?.();
        clearExpiredCookie();
      }
      return new ApiError({
        code: refusedSession != null ? 'sessionExpired' : 'http',
        data: error,
        headers: response.headers,
        status: response.status,
      });
    }
    if (error instanceof DOMException && error.name === 'TimeoutError') {
      return new ApiError({ code: 'timeout' });
    }
    return error;
  });
}

class MissingTournamentLink extends Error {}

/** A temporary outage can keep showing the last result. A revoked link cannot. */
export function tournamentUnavailable(error: unknown) {
  const status = getResponseStatus(error);
  return error instanceof MissingTournamentLink || status === 403 || status === 404;
}

async function fetchTournamentByLink(tournamentKey: string, signal?: AbortSignal) {
  const { data } = await OpenApi.getTournamentsApiTournamentsGet({
    query: { endpoint_name: tournamentKey },
    signal,
    throwOnError: true,
  });
  const tournament = data.data[0];
  if (!tournament) {
    throw new MissingTournamentLink(
      getI18n().t('errors.noTournamentWithLink', { link: tournamentKey }),
    );
  }
  return tournament;
}

/** The Details pages: one answer for everything, which the API keeps ready for every visitor. */
async function fetchDetailsBundle(
  tournamentKey: string,
  isAuthenticated: boolean,
  signal?: AbortSignal,
): Promise<TournamentBundle> {
  const numeric = isNumericIdentifier(tournamentKey);
  if (!numeric && !isAuthenticated) {
    const { data } = await OpenApi.getTournamentDetailsByLinkApiTournamentsByLinkEndpointDetailsGet(
      {
        path: { endpoint: tournamentKey },
        signal,
        throwOnError: true,
      },
    );
    return { view: 'public', canManage: false, data: data.data };
  }
  const tournamentId = numeric
    ? Number(tournamentKey)
    : (await fetchTournamentByLink(tournamentKey, signal)).id;
  const path = { tournament_id: tournamentId };
  const [details, access] = await Promise.all([
    OpenApi.getTournamentDetailsByIdApiTournamentsTournamentIdDetailsGet({
      path,
      signal,
      throwOnError: true,
    }),
    isAuthenticated
      ? OpenApi.getTournamentAccessApiTournamentsTournamentIdAccessGet({
          path,
          signal,
          throwOnError: true,
        })
      : null,
  ]);
  return {
    view: 'public',
    canManage: access?.data.data.can_manage ?? false,
    data: details.data.data,
  };
}

/**
 * The workspace: one answer, from one database snapshot, so that the stages, the choices for
 * their slots, the standings and who would advance agree. Someone who can't manage the
 * tournament gets its Details pages' data instead.
 */
async function fetchWorkspaceBundle(
  tournamentKey: string,
  signal?: AbortSignal,
): Promise<TournamentBundle> {
  if (!isNumericIdentifier(tournamentKey)) {
    throw new Error(getI18n().t('errors.organizerViewNeedsId'));
  }

  try {
    const { data } = await OpenApi.getTournamentWorkspaceApiTournamentsTournamentIdWorkspaceGet({
      path: { tournament_id: Number(tournamentKey) },
      signal,
      throwOnError: true,
    });
    return { view: 'workspace', data: data.data };
  } catch (error) {
    if (getResponseStatus(error) !== 403) throw error;
    return fetchDetailsBundle(tournamentKey, false, signal);
  }
}

/**
 * Everything a tournament page shows. `signal` cancels its requests, as when the page is left
 * before they finish.
 */
export function fetchTournamentBundle(
  tournamentKey: string,
  dashboardMode: boolean,
  isAuthenticated: boolean,
  signal?: AbortSignal,
): Promise<TournamentBundle> {
  return dashboardMode
    ? fetchDetailsBundle(tournamentKey, isAuthenticated, signal)
    : fetchWorkspaceBundle(tournamentKey, signal);
}
