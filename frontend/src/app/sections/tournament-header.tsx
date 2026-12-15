import { type ReactNode } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { NavLink } from 'react-router';

import * as OpenApi from '../../openapi';
import { TournamentStatusBadge } from '../components/tournament-status-badge';
import { tournamentDateLabel } from '../format';
import { tournamentPages, tournamentSections } from '../tournament-pages';
import { tournamentLogoUrl } from '../urls';
import { cx } from '../utils';

export type Tab = { end?: boolean; label: string; to: string };

export function detailsTabs(
  publicPath: string,
  {
    hasGroups,
    hasBrackets,
    hasStats,
  }: { hasGroups: boolean; hasBrackets: boolean; hasStats: boolean },
  t: TFunction,
): Tab[] {
  return tournamentSections.flatMap((section) => {
    const page = tournamentPages[section];
    if (page.view !== 'public' || page.label === null) return [];
    if (section === 'dashboard-standings' && !hasGroups) return [];
    if (section === 'dashboard-bracket' && !hasBrackets) return [];
    if (section === 'dashboard-stats' && !hasStats) return [];
    return [{ end: !page.suffix, label: t(page.label), to: publicPath + page.suffix }];
  });
}

export function workspaceTabs(tournamentId: number, t: TFunction): Tab[] {
  const base = `/tournaments/${tournamentId}`;
  return Object.values(tournamentPages)
    .filter((page) => page.view === 'workspace')
    .map(({ label, suffix }) => ({ end: !suffix, label: t(label), to: base + suffix }));
}

export function TournamentHeader({
  actions,
  matchCount,
  matchesPlayed,
  tabs,
  teamCount,
  tournament,
}: {
  actions: ReactNode;
  matchCount: number;
  matchesPlayed: number;
  tabs: Tab[];
  teamCount: number;
  tournament: OpenApi.Tournament;
}) {
  const { t } = useTranslation();
  const logoUrl = tournamentLogoUrl(tournament);

  return (
    <header className="space-y-4 border-b border-base-300 pb-3">
      <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
        <div className="space-y-2">
          <h1 className="flex items-center gap-3 font-display text-2xl font-semibold tracking-tight md:text-3xl">
            {/* Decorative: the name is right next to it. */}
            {logoUrl ? (
              <img alt="" className="size-10 shrink-0 rounded-field object-contain" src={logoUrl} />
            ) : null}
            {tournament.name}
          </h1>
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm text-base-content/75">
            <TournamentStatusBadge tournament={tournament} />
            <span>{tournamentDateLabel(tournament, t)}</span>
            <span aria-hidden="true" className="hidden sm:inline">
              ·
            </span>
            <span>{t('common.teamCount', { count: teamCount })}</span>
            {matchCount > 0 ? (
              <>
                <span aria-hidden="true" className="hidden sm:inline">
                  ·
                </span>
                <span className="font-mono text-xs sm:text-sm tabular-nums">
                  {t('common.matchesPlayed', { played: matchesPlayed, total: matchCount })}
                </span>
              </>
            ) : null}
          </p>
        </div>
        {actions}
      </div>
      {/* Single-row horizontal scroll-snap pill bar so mobile phones never wrap into 2-3 rows. */}
      <nav
        aria-label={t('tournament.pages')}
        className="flex flex-nowrap items-center gap-1.5 overflow-x-auto pb-1 snap-x snap-mandatory"
      >
        {tabs.map((tab) => (
          <NavLink
            className={({ isActive }) =>
              cx(
                'tab shrink-0 snap-start rounded-field px-3 py-1.5 text-sm font-medium whitespace-nowrap transition',
                isActive
                  ? 'tab-active bg-primary text-primary-content'
                  : 'bg-base-200 text-base-content/80 hover:bg-base-300 hover:text-base-content',
              )
            }
            end={tab.end}
            key={tab.to}
            to={tab.to}
          >
            {tab.label}
          </NavLink>
        ))}
      </nav>
    </header>
  );
}
