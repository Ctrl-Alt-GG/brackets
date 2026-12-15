import { lazy, Suspense, useMemo, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link, Navigate, useLocation, useParams } from 'react-router';

import { fetchTournamentBundle, TOURNAMENT_BUNDLE_QUERY_KEY, tournamentUnavailable } from '../api';
import { useMyTeam, useSession } from '../hooks';
import { TournamentContext } from '../tournament-context';
import type { TournamentBundle } from '../types';
import { counterpartSuffix, tournamentPages, type TournamentSection } from '../tournament-pages';
import { getErrorMessage } from '../errors';
import {
  compareMatchesByTime,
  flattenMatches,
  hasBracketView,
  hasPlayerStatistics,
  isBracket,
  isScored,
} from '../matches';
import { loginPath, publicTournamentPath, tournamentLogoUrl } from '../urls';
import { EmptyState, ErrorState, LoadingState, PageShell } from '../ui';
import { BigScreenHeader } from '../components/big-screen';
import { detailsTabs, TournamentHeader, workspaceTabs } from '../sections/tournament-header';
import { OverviewSection } from '../sections/tournament-overview';
import { BracketSection } from '../sections/tournament-bracket';
import { BigScreenSchedule, ScheduleSection } from '../sections/tournament-schedule';
import { StandingsSection } from '../sections/tournament-standings';
import { TeamDetailSection, TeamDirectorySection } from '../sections/tournament-teams';

// Only organizers open the workspace, so visitors never download its forms.
const PlayersSection = lazy(() =>
  import('../sections/tournament-roster').then((module) => ({ default: module.PlayersSection })),
);
const TeamsSection = lazy(() =>
  import('../sections/tournament-roster').then((module) => ({ default: module.TeamsSection })),
);
const RankingsSection = lazy(() =>
  import('../sections/tournament-rankings').then((module) => ({
    default: module.RankingsSection,
  })),
);
const SettingsSection = lazy(() =>
  import('../sections/tournament-settings').then((module) => ({
    default: module.SettingsSection,
  })),
);
const StagesSection = lazy(() =>
  import('../sections/tournament-stages').then((module) => ({
    default: module.StagesSection,
  })),
);

// Players' statistics load with the page that shows them.
const StatsSection = lazy(() =>
  import('../sections/tournament-stats').then((module) => ({ default: module.StatsSection })),
);

/** The page itself, once the tournament has loaded. */
function TournamentView({
  bundle: result,
  dataUpdatedAt,
  isStale,
  section,
  teamId,
  tournamentKey,
}: {
  bundle: TournamentBundle;
  dataUpdatedAt: number;
  isStale: boolean;
  section: TournamentSection;
  teamId: number | null;
  tournamentKey: string;
}) {
  const { t } = useTranslation();
  const { data: bundle } = result;
  const { tournament } = bundle;
  const workspace = result.view === 'workspace' ? result.data : null;
  const matchzy = workspace?.matchzy ?? null;
  const page = tournamentPages[section];
  const dashboardMode = result.view === 'public';
  const isBigScreen = page.view === 'screen';
  const [myTeamId, setMyTeamId] = useMyTeam(tournament.id);

  const teamMap = useMemo(
    () => new Map(bundle.teams.map((team) => [team.id, team] as const)),
    [bundle.teams],
  );
  const stageItems = useMemo(
    () => bundle.stages.flatMap((stage) => stage.stage_items),
    [bundle.stages],
  );
  const stageItemsById = useMemo(
    () => new Map(stageItems.map((item) => [item.id, item] as const)),
    [stageItems],
  );
  // Draft rounds are only shown in the stage editor, until they are published.
  const matches = useMemo(
    () =>
      flattenMatches(bundle.stages)
        .filter(({ round }) => !round.is_draft)
        .toSorted(compareMatchesByTime),
    [bundle.stages],
  );

  const publicPath = dashboardMode
    ? `/tournaments/${tournamentKey}/dashboard`
    : publicTournamentPath(tournament);
  const hasGroups = stageItems.some((stageItem) => !isBracket(stageItem));
  const hasBrackets = stageItems.some(hasBracketView);
  const team = teamMap.get(teamId ?? -1);
  const pageTitle = page.label === null ? team?.name : page.suffix ? t(page.label) : undefined;
  const otherSuffix = counterpartSuffix(section) ?? '';
  // A remembered team can have been deleted since, and a screen at the venue is for everyone.
  const shownTeamId = !isBigScreen && teamMap.has(myTeamId ?? -1) ? myTeamId : null;
  // The same object until something in it changes, so a refresh of the tournament doesn't make
  // everything that reads it render again.
  const context = useMemo(
    () => ({
      isBigScreen,
      matchzy,
      myTeamId: shownTeamId,
      publicPath,
      setMyTeamId,
      tournamentId: tournament.id,
    }),
    [matchzy, isBigScreen, publicPath, setMyTeamId, shownTeamId, tournament.id],
  );

  let content: ReactNode;
  switch (section) {
    case 'overview':
    case 'dashboard':
      content = (
        <OverviewSection
          bundle={bundle}
          matches={matches}
          stageItemsById={stageItemsById}
          workspace={!dashboardMode}
        />
      );
      break;
    case 'schedule':
    case 'dashboard-schedule':
      content = (
        <ScheduleSection
          bigScreenPath={`${publicPath}/present/schedule`}
          workspace={workspace}
          matches={matches}
          stageItemsById={stageItemsById}
        />
      );
      break;
    case 'dashboard-standings':
      content =
        !hasGroups && hasBrackets ? (
          <Navigate replace to={`${publicPath}/bracket`} />
        ) : (
          <StandingsSection
            bigScreenPath={`${publicPath}/present/standings`}
            rankings={bundle.rankings}
            stages={bundle.stages}
            standings={bundle.standings}
            teamMap={teamMap}
          />
        );
      break;
    case 'dashboard-bracket':
      content = hasBrackets ? (
        <BracketSection
          bigScreenPath={`${publicPath}/present/bracket`}
          stages={bundle.stages}
          stageItemsById={stageItemsById}
          tournamentId={tournament.id}
        />
      ) : hasGroups ? (
        <Navigate replace to={`${publicPath}/standings`} />
      ) : (
        <EmptyState text={t('tournament.noBracketText')} title={t('tournament.noBracketTitle')} />
      );
      break;
    case 'dashboard-teams':
      content = <TeamDirectorySection teams={bundle.teams} />;
      break;
    case 'dashboard-team':
      content = (
        <TeamDetailSection
          bundle={bundle}
          matches={matches}
          stageItemsById={stageItemsById}
          teamId={teamId}
        />
      );
      break;
    case 'dashboard-stats':
      content = <StatsSection tournamentId={tournament.id} />;
      break;
    case 'dashboard-present-schedule':
      content = <BigScreenSchedule matches={matches} stageItemsById={stageItemsById} />;
      break;
    case 'dashboard-present-standings':
      content = (
        <>
          {hasGroups || !hasBrackets ? (
            <StandingsSection
              compact
              rankings={bundle.rankings}
              stages={bundle.stages}
              standings={bundle.standings}
              teamMap={teamMap}
            />
          ) : null}
          {!hasGroups && hasBrackets ? (
            <BracketSection
              stages={bundle.stages}
              stageItemsById={stageItemsById}
              tournamentId={tournament.id}
            />
          ) : null}
        </>
      );
      break;
    case 'dashboard-present-bracket':
      content = hasBrackets ? (
        <BracketSection
          stages={bundle.stages}
          stageItemsById={stageItemsById}
          tournamentId={tournament.id}
        />
      ) : (
        <Navigate replace to={`${publicPath}/present/standings`} />
      );
      break;
    case 'players':
      content = <PlayersSection bundle={bundle} />;
      break;
    case 'teams':
      content = <TeamsSection bundle={bundle} />;
      break;
    case 'rankings':
      content = <RankingsSection bundle={bundle} teamMap={teamMap} />;
      break;
    case 'settings':
      content = <SettingsSection tournament={tournament} />;
      break;
    case 'stages':
      content = workspace && <StagesSection bundle={workspace} />;
      break;
  }

  const publicUrl =
    tournament.dashboard_public && typeof window !== 'undefined'
      ? new URL(publicTournamentPath(tournament), window.location.origin).href
      : undefined;
  const bigScreenCyclePaths = [
    `${publicPath}/present/schedule`,
    ...(hasGroups ? [`${publicPath}/present/standings`] : []),
    ...(hasBrackets ? [`${publicPath}/present/bracket`] : []),
  ];

  return (
    <TournamentContext.Provider value={context}>
      <title>
        {[pageTitle, tournament.name, 'Ctrl-Alt-GG Bracket'].filter(Boolean).join(' · ')}
      </title>
      {isBigScreen ? (
        <section className="space-y-5">
          <BigScreenHeader
            cyclePaths={bigScreenCyclePaths}
            dataUpdatedAt={dataUpdatedAt}
            fallbackExitPath={`${publicPath}${otherSuffix}`}
            logoUrl={tournamentLogoUrl(tournament)}
            publicUrl={publicUrl}
            stale={isStale}
            title={tournament.name}
          />
          {content}
        </section>
      ) : (
        <section className="space-y-6">
          <TournamentHeader
            actions={
              // Organizers switch between the two views of the page they are on.
              dashboardMode ? (
                result.canManage ? (
                  <Link
                    className="btn btn-ghost btn-sm"
                    to={`/tournaments/${tournament.id}${otherSuffix}`}
                  >
                    {t('common.organizerView')}
                  </Link>
                ) : null
              ) : (
                <Link className="btn btn-ghost btn-sm" to={`${publicPath}${otherSuffix}`}>
                  {t('common.publicView')}
                </Link>
              )
            }
            matchCount={matches.length}
            matchesPlayed={matches.filter((entry) => isScored(entry.match)).length}
            tabs={
              dashboardMode
                ? detailsTabs(
                    publicPath,
                    { hasGroups, hasBrackets, hasStats: hasPlayerStatistics(bundle.stages) },
                    t,
                  )
                : workspaceTabs(tournament.id, t)
            }
            teamCount={bundle.teams.length}
            tournament={tournament}
          />
          <Suspense fallback={<LoadingState title={t('common.loading')} />}>{content}</Suspense>
        </section>
      )}
    </TournamentContext.Provider>
  );
}

export function TournamentPage({ section }: { section: TournamentSection }) {
  const { t } = useTranslation();
  const params = useParams();
  const { pathname } = useLocation();
  const [session] = useSession();
  const tournamentKey = params.tournamentKey ?? '';
  const page = tournamentPages[section];
  const dashboardMode = page.view !== 'workspace';
  const isAuthenticated = Boolean(session);
  const detailsSuffix = counterpartSuffix(section);
  const isLockedOut = !dashboardMode && !isAuthenticated;

  // Refetching keeps showing the current data, so open panels and forms survive every save.
  // Leaving the page, or a newer load of it, cancels the requests of the one before.
  const workspace = useQuery({
    enabled: Boolean(tournamentKey) && !isLockedOut,
    queryFn: ({ signal }) =>
      fetchTournamentBundle(tournamentKey, dashboardMode, isAuthenticated, signal),
    queryKey: [...TOURNAMENT_BUNDLE_QUERY_KEY, tournamentKey, dashboardMode, session?.user_id],
    // The Details pages follow a live event, and the big screens run unattended. Organizers
    // work side by side during an event, so the workspace also picks up what the others changed,
    // less often. A form that is being filled in keeps what was typed into it (`useSavedForm`).
    refetchInterval: dashboardMode ? 30_000 : 60_000,
  });

  if (isLockedOut && detailsSuffix != null) {
    return <Navigate replace to={`/tournaments/${tournamentKey}/dashboard${detailsSuffix}`} />;
  }

  if (isLockedOut) {
    return (
      <ErrorState
        action={
          <Link className="btn btn-primary btn-sm" to={loginPath(pathname)}>
            {t('nav.organizerLogin')}
          </Link>
        }
        error={t('tournament.organizersOnlyText')}
        title={t('tournament.organizersOnlyTitle')}
      />
    );
  }

  if (workspace.isPending) {
    return <LoadingState title={t('tournament.loading')} />;
  }

  if (!workspace.data || tournamentUnavailable(workspace.error)) {
    return (
      <ErrorState
        action={
          <button className="btn btn-sm" onClick={() => void workspace.refetch()} type="button">
            {t('common.retry')}
          </button>
        }
        error={getErrorMessage(workspace.error)}
        title={t('tournament.loadFailed')}
      />
    );
  }

  const {
    view,
    data: { tournament },
  } = workspace.data;

  if (!dashboardMode && view === 'public' && detailsSuffix != null) {
    return <Navigate replace to={`/tournaments/${tournamentKey}/dashboard${detailsSuffix}`} />;
  }

  if (!dashboardMode && view === 'public') {
    return (
      <ErrorState
        action={
          <Link className="btn btn-primary btn-sm" to={publicTournamentPath(tournament)}>
            {t('tournament.openDetails')}
          </Link>
        }
        error={t('tournament.readOnlyText')}
        title={t('tournament.readOnlyTitle')}
      />
    );
  }

  return (
    <>
      {workspace.isRefetchError || workspace.fetchStatus === 'paused' ? (
        <div className="alert alert-warning alert-soft flex-wrap" role="alert">
          <div>
            <p className="font-semibold">{t('tournament.stale')}</p>
            <p className="text-sm">
              {t('tournament.lastUpdated', {
                time: new Date(workspace.dataUpdatedAt).toLocaleString(),
              })}
            </p>
          </div>
          <button
            className="btn btn-sm"
            disabled={workspace.isFetching}
            onClick={() => void workspace.refetch()}
            type="button"
          >
            {workspace.isFetching ? t('tournament.retrying') : t('tournament.retryUpdates')}
          </button>
        </div>
      ) : null}
      <TournamentView
        key={tournament.id}
        bundle={workspace.data}
        dataUpdatedAt={workspace.dataUpdatedAt}
        isStale={workspace.isRefetchError || workspace.fetchStatus === 'paused'}
        section={section}
        teamId={params.teamId ? Number(params.teamId) : null}
        tournamentKey={tournamentKey}
      />
    </>
  );
}

export function NotFoundPage() {
  const { t } = useTranslation();
  return (
    <PageShell title={t('errors.pageNotFound')}>
      <EmptyState
        action={
          <Link className="btn btn-primary btn-sm" to="/">
            {t('errors.backToTournaments')}
          </Link>
        }
        text={t('errors.nothingHereText')}
        title={t('errors.nothingHereTitle')}
      />
    </PageShell>
  );
}
