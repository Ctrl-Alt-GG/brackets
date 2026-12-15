import { lazy, Suspense } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';

import * as OpenApi from '../../openapi';
import { getTournamentsApiTournamentsGetOptions } from '../../openapi/@tanstack/react-query.gen';
import { useServerNow } from '../clock';
import { TournamentStatusBadge } from '../components/tournament-status-badge';
import { useSession } from '../hooks';
import { EmptyState, ErrorState, LoadingState, PageShell, Surface, SurfaceHeading } from '../ui';
import { getErrorMessage } from '../errors';
import { tournamentDateLabel } from '../format';
import { tournamentPhase } from '../tournament-rules';
import { publicTournamentPath } from '../urls';

function byStartTime(left: OpenApi.Tournament, right: OpenApi.Tournament) {
  return new Date(left.start_time).getTime() - new Date(right.start_time).getTime();
}

function TournamentCard({
  now,
  tournament,
}: {
  now: number;
  tournament: OpenApi.TournamentWithAccess;
}) {
  const { t } = useTranslation();
  const detailsPath = publicTournamentPath(tournament);
  const canManage = tournament.can_manage;
  const primaryPath = canManage ? `/tournaments/${tournament.id}` : detailsPath;

  return (
    <article className="card border border-base-300 bg-base-200 transition hover:border-primary/50">
      <div className="card-body gap-3 p-4">
        <div className="space-y-1.5">
          <TournamentStatusBadge now={now} tournament={tournament} />
          <h3 className="card-title font-display text-lg">
            <Link className="link-hover focus-visible:outline-primary" to={primaryPath}>
              {tournament.name}
            </Link>
          </h3>
          <p className="text-sm text-base-content/75">{tournamentDateLabel(tournament, t, now)}</p>
          {canManage ? (
            <p className="text-sm text-base-content/75">
              {t('home.timing', {
                duration: tournament.duration_minutes,
                margin: tournament.margin_minutes,
              })}
            </p>
          ) : null}
        </div>
        <div className="card-actions mt-auto flex-wrap gap-2 pt-1">
          <Link className="btn btn-primary btn-sm" to={primaryPath}>
            {canManage ? t('common.organizerView') : t('common.details')}
          </Link>
          {canManage && tournament.dashboard_public ? (
            <Link className="btn btn-soft btn-sm" to={detailsPath}>
              {t('common.publicView')}
            </Link>
          ) : null}
        </div>
      </div>
    </article>
  );
}

function TournamentGroup({
  nested,
  now,
  title,
  tournaments,
}: {
  nested: boolean;
  now: number;
  title: string;
  tournaments: OpenApi.TournamentWithAccess[];
}) {
  if (tournaments.length === 0) return null;
  const Heading = nested ? 'h3' : 'h2';

  return (
    <section className="space-y-3">
      <Heading className="font-display text-lg font-semibold text-base-content/90">{title}</Heading>
      <div className="grid gap-3 md:grid-cols-2">
        {tournaments.map((tournament) => (
          <TournamentCard key={tournament.id} now={now} tournament={tournament} />
        ))}
      </div>
    </section>
  );
}

/**
 * Running and upcoming tournaments in the order they start, then the most recent finished ones.
 * A tournament that is over belongs with the finished ones whether or not it was archived.
 */
function TournamentList({
  nested = false,
  now,
  tournaments,
}: {
  /** Under a heading of its own, which makes the groups subheadings. */
  nested?: boolean;
  now: number;
  tournaments: OpenApi.TournamentWithAccess[];
}) {
  const { t } = useTranslation();
  const active = tournaments
    .filter((tournament) => tournamentPhase(tournament, now) !== 'finished')
    .toSorted(byStartTime);
  const finished = tournaments
    .filter((tournament) => tournamentPhase(tournament, now) === 'finished')
    .toSorted(byStartTime)
    .toReversed();

  return (
    <div className="space-y-6">
      <TournamentGroup
        nested={nested}
        now={now}
        title={t('home.runningAndUpcoming')}
        tournaments={active}
      />
      <TournamentGroup
        nested={nested}
        now={now}
        title={t('home.finished')}
        tournaments={finished}
      />
    </div>
  );
}

// Only organizers create tournaments, so visitors never download the form.
const NewTournamentForm = lazy(() =>
  import('./new-tournament-form').then((module) => ({ default: module.NewTournamentForm })),
);

export function HomePage() {
  const { t } = useTranslation();
  const [session] = useSession();
  const canManage = Boolean(session);
  // The page stays open at the venue: a tournament that starts meanwhile moves on to running.
  const now = useServerNow();
  // Everyone sees the public tournaments: the running ones, and finished ones with the Details
  // page enabled. Organizers also see every tournament they run, and which ones those are.
  const tournaments = useQuery(
    getTournamentsApiTournamentsGetOptions({ query: { filter_: 'ALL' } }),
  );

  const all = tournaments.data?.data ?? [];
  const mine = all.filter((tournament) => tournament.can_manage);
  const others = all.filter((tournament) => !tournament.can_manage);

  const tournamentList = tournaments.isPending ? (
    <LoadingState title={t('home.loading')} />
  ) : tournaments.error ? (
    <ErrorState
      action={
        <button className="btn btn-sm" onClick={() => void tournaments.refetch()} type="button">
          {t('common.retry')}
        </button>
      }
      error={getErrorMessage(tournaments.error)}
      title={t('home.loadFailed')}
    />
  ) : all.length === 0 ? (
    <EmptyState
      text={canManage ? t('home.emptyOrganizer') : t('home.emptyVisitor')}
      title={t('home.emptyTitle')}
    />
  ) : canManage ? (
    <div className="space-y-8">
      <section className="space-y-4">
        <h2 className="font-display text-xl font-semibold">{t('home.yours')}</h2>
        {mine.length > 0 ? (
          <TournamentList nested now={now} tournaments={mine} />
        ) : (
          <p className="text-sm text-base-content/75">{t('home.emptyOrganizer')}</p>
        )}
      </section>
      {others.length > 0 ? (
        <section className="space-y-4">
          <h2 className="font-display text-xl font-semibold">{t('home.others')}</h2>
          <TournamentList nested now={now} tournaments={others} />
        </section>
      ) : null}
    </div>
  ) : (
    <TournamentList now={now} tournaments={all} />
  );

  return (
    <PageShell title={t('home.title')}>
      <title>{`${t('home.title')} · Ctrl-Alt-GG Bracket`}</title>
      {!canManage ? (
        tournamentList
      ) : (
        <div className="grid items-start gap-6 xl:grid-cols-[1.6fr_1fr]">
          {tournamentList}
          <Surface>
            <SurfaceHeading title={t('workspace.newTournament')} />
            <Suspense fallback={<LoadingState title={t('common.loading')} />}>
              <NewTournamentForm />
            </Suspense>
          </Surface>
        </div>
      )}
    </PageShell>
  );
}
