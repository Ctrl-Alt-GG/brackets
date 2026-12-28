import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import {
  createBrowserRouter,
  createPath,
  isRouteErrorResponse,
  Link,
  Navigate,
  Outlet,
  ScrollRestoration,
  useLocation,
  useMatches,
  useRouteError,
} from 'react-router';
import { useTranslation } from 'react-i18next';
import { Toaster } from 'sonner';

import { setUnauthorizedHandler } from './app/api';
import { ConfirmDialogHost } from './app/confirm';
import { useSession } from './app/hooks';
import { HomePage } from './app/pages/home-page';
import { NotFoundPage, TournamentPage } from './app/pages/tournament-page';
import { queryClient } from './app/query-client';
import {
  getUserApiUsersMeGetOptions,
  logoutApiLogoutPostMutation,
} from './openapi/@tanstack/react-query.gen';
import { tournamentPages, tournamentSections } from './app/tournament-pages';
import { ErrorState, LoadingState, TopNav } from './app/ui';
import { loginPath } from './app/urls';
import { cx } from './app/utils';

// Visitors only need the tournament pages, so the account pages load when someone opens them.
const LoginPage = lazy(() =>
  import('./app/pages/auth-pages').then((module) => ({ default: module.LoginPage })),
);
const RegisterPage = lazy(() =>
  import('./app/pages/auth-pages').then((module) => ({ default: module.RegisterPage })),
);
const RosterPage = lazy(() =>
  import('./app/pages/roster-page').then((module) => ({ default: module.RosterPage })),
);
const UserPage = lazy(() =>
  import('./app/pages/user-page').then((module) => ({ default: module.UserPage })),
);

function RootLayout() {
  const { t } = useTranslation();
  const [session, setSession] = useSession();
  const [expired, setExpired] = useState(false);
  if (expired && session) setExpired(false);
  const location = useLocation();
  const view = useMatches().at(-1)?.handle;
  // A big screen at the venue shows the tournament only, without the site's navigation.
  const isBigScreen = view === 'screen';
  const showExpiry = expired && !session && !isBigScreen;
  const login = loginPath(createPath(location));
  // Only the API can remove the HttpOnly cookie. A failed request leaves the browser signed in.
  const logout = useMutation({
    ...logoutApiLogoutPostMutation(),
    meta: { invalidates: [], successMessage: t('session.loggedOut') },
    onSuccess: () => setSession(null),
  });

  useEffect(
    () =>
      setUnauthorizedHandler(() => {
        setSession(null);
        setExpired(true);
      }),
    [setSession],
  );

  // The page only remembers who signed in. The session itself is a cookie, which can end without
  // the page noticing: it expires overnight, or the organizer signs out on another device. A
  // tournament page would then quietly turn read-only. Asking who is signed in settles it: the
  // API answers 401, which signs this page out as well. It is asked again when the organizer
  // comes back to the tab.
  const me = useQuery({
    ...getUserApiUsersMeGetOptions(),
    enabled: Boolean(session),
    refetchInterval: 5 * 60_000,
    retry: false,
    staleTime: 60_000,
  });
  const currentName = me.data?.data.name;
  useEffect(() => {
    if (session && currentName && currentName !== session.name) {
      setSession({ ...session, name: currentName });
    }
  }, [currentName, session, setSession]);

  // The visitor's queries can already be in flight when this effect runs. Resetting clears
  // signed-in data and refetches active queries without detaching their observers.
  const hadSession = useRef(Boolean(session));
  useEffect(() => {
    if (hadSession.current && !session) {
      queryClient.getMutationCache().clear();
      queryClient.removeQueries({ predicate: (query) => query.getObserversCount() === 0 });
      void queryClient.resetQueries();
    }
    hadSession.current = Boolean(session);
  }, [session]);

  return (
    <div className="min-h-screen">
      <Toaster closeButton position="bottom-right" richColors theme="dark" />
      <ConfirmDialogHost key={session?.started ?? session?.user_id ?? 'visitor'} />
      {isBigScreen ? null : (
        <TopNav
          currentUserName={session?.name ?? null}
          logoutPending={logout.isPending}
          onLogout={() => logout.mutate({})}
          session={session}
        />
      )}
      <main
        className={cx(
          'mx-auto flex flex-col gap-6 px-5 py-8 md:px-8 md:py-10',
          isBigScreen ? 'max-w-[110rem]' : 'max-w-7xl',
        )}
      >
        {showExpiry && view !== 'workspace' ? (
          <div className="alert alert-info alert-soft flex flex-wrap gap-3" role="status">
            {location.pathname === '/login' ? (
              t('session.expired')
            ) : (
              <>
                <span className="grow basis-72">{t('session.expiredPublic')}</span>
                <Link className="btn btn-primary btn-sm" to={login}>
                  {t('login.logIn')}
                </Link>
                <button
                  className="btn btn-ghost btn-sm"
                  onClick={() => setExpired(false)}
                  type="button"
                >
                  {t('session.dismiss')}
                </button>
              </>
            )}
          </div>
        ) : null}
        {session && logout.isError ? (
          <ErrorState
            action={
              <button
                className="btn btn-sm"
                disabled={logout.isPending}
                onClick={() => logout.mutate({})}
                type="button"
              >
                {t('session.retryLogout')}
              </button>
            }
            error={t('session.logoutFailedText')}
            title={t('session.logoutFailedTitle')}
          />
        ) : null}
        <Suspense fallback={<LoadingState title={t('common.loading')} />}>
          {showExpiry && view === 'workspace' ? <Navigate replace to={login} /> : <Outlet />}
        </Suspense>
      </main>
      {/* Also scrolls to the element a link's hash names, such as a group in the standings. */}
      <ScrollRestoration />
    </div>
  );
}

function RouteError() {
  const { t } = useTranslation();
  const error = useRouteError();
  const message = isRouteErrorResponse(error)
    ? error.statusText
    : error instanceof Error
      ? error.message
      : t('errors.unexpected');

  return (
    <ErrorState
      action={
        <button className="btn btn-sm" onClick={() => window.location.reload()} type="button">
          {t('errors.reload')}
        </button>
      }
      error={message}
      title={t('errors.renderFailed')}
    />
  );
}

export const router = createBrowserRouter([
  {
    element: <RootLayout />,
    children: [
      {
        // Inside the layout, so a page that fails keeps the site's navigation.
        errorElement: <RouteError />,
        children: [
          { element: <HomePage />, path: '/' },
          { element: <LoginPage />, path: '/login' },
          { element: <RegisterPage />, path: '/create-account' },
          { element: <RosterPage />, handle: 'workspace', path: '/roster' },
          { element: <UserPage />, handle: 'workspace', path: '/user' },
          ...tournamentSections.map((section) => {
            const { view, suffix } = tournamentPages[section];
            return {
              element: <TournamentPage section={section} />,
              handle: view,
              path: `/tournaments/:tournamentKey${view === 'workspace' ? '' : '/dashboard'}${suffix}`,
            };
          }),
          // Finished matches are part of the schedule now.
          {
            element: <Navigate relative="path" replace to="../schedule" />,
            path: '/tournaments/:tournamentKey/results',
          },
          {
            element: <Navigate relative="path" replace to="../schedule" />,
            path: '/tournaments/:tournamentKey/dashboard/present/courts',
          },
          { element: <NotFoundPage />, path: '*' },
        ],
      },
    ],
  },
]);
