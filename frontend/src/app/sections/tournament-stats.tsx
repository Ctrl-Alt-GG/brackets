import { useQuery } from '@tanstack/react-query';
import type { ParseKeys } from 'i18next';
import { useMemo, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import * as OpenApi from '../../openapi';
import { getPlayerStatsApiTournamentsTournamentIdPlayerStatsGetOptions } from '../../openapi/@tanstack/react-query.gen';
import { TeamLink } from '../components/team-link';
import { getErrorMessage } from '../errors';
import { formatStatistic } from '../format';
import { Surface, SurfaceHeading } from '../ui';
import { cx } from '../utils';

type Player = OpenApi.LeaderboardPlayer;

type ColumnId =
  | 'name'
  | 'team_name'
  | 'games'
  | 'rounds'
  | 'kills'
  | 'deaths'
  | 'kd'
  | 'adr'
  | 'headshot_percentage'
  | 'enemy4ks'
  | 'enemy5ks'
  | 'clutch_wins'
  | 'entry_wins';

type ColumnDef = {
  id: ColumnId;
  label: ParseKeys;
  title?: ParseKeys;
  numeric?: boolean;
  sortDescFirst?: boolean;
  value: (player: Player) => string | number | null;
  render: (player: Player) => ReactNode;
};

const names = new Intl.Collator(undefined, { sensitivity: 'base' });

function totalColumn(
  id:
    | 'clutch_wins'
    | 'deaths'
    | 'enemy4ks'
    | 'enemy5ks'
    | 'entry_wins'
    | 'games'
    | 'kills'
    | 'rounds',
  label: ParseKeys,
  title?: ParseKeys,
): ColumnDef {
  return {
    id,
    label,
    numeric: true,
    render: (player) => player[id],
    sortDescFirst: true,
    title,
    value: (player) => player[id],
  };
}

function averageColumn(
  id: 'adr' | 'headshot_percentage' | 'kd',
  label: ParseKeys,
  title: ParseKeys,
  unit = '',
): ColumnDef {
  return {
    id,
    label,
    numeric: true,
    render: (player) => formatStatistic(player[id], unit),
    sortDescFirst: true,
    title,
    value: (player) => player[id],
  };
}

const COLUMNS: ColumnDef[] = [
  {
    id: 'name',
    label: 'series.player',
    render: (player) => player.name,
    value: (player) => player.name,
  },
  {
    id: 'team_name',
    label: 'stats.team',
    render: (player) =>
      player.team_id == null ? (
        '-'
      ) : (
        <TeamLink teamId={player.team_id}>{player.team_name}</TeamLink>
      ),
    value: (player) => player.team_name,
  },
  totalColumn('games', 'stats.maps'),
  totalColumn('rounds', 'stats.rounds'),
  totalColumn('kills', 'series.kills', 'series.killsLong'),
  totalColumn('deaths', 'series.deaths', 'series.deathsLong'),
  averageColumn('kd', 'stats.kd', 'stats.kdLong'),
  averageColumn('adr', 'series.adr', 'series.adrLong'),
  averageColumn('headshot_percentage', 'series.headshots', 'series.headshotsLong', '%'),
  totalColumn('enemy4ks', 'stats.fourKills'),
  totalColumn('enemy5ks', 'stats.fiveKills'),
  totalColumn('clutch_wins', 'stats.clutchWins', 'stats.clutchWinsLong'),
  totalColumn('entry_wins', 'series.entries', 'series.entriesLong'),
];

const COLUMNS_BY_ID = new Map(COLUMNS.map((column) => [column.id, column] as const));

/** Best average damage first. A column's heading sorts by it; equal values keep name order. */
function Leaderboard({ players }: { players: Player[] }) {
  const { t } = useTranslation();
  const [sort, setSort] = useState<{ desc: boolean; id: ColumnId }>({ desc: true, id: 'adr' });

  const sortedPlayers = useMemo(() => {
    const column = COLUMNS_BY_ID.get(sort.id) ?? COLUMNS[0];
    const dir = sort.desc ? -1 : 1;
    return players.toSorted((left, right) => {
      const a = column.value(left);
      const b = column.value(right);
      // Missing averages / teams always stay at the bottom regardless of sort direction.
      if (a == null && b == null) return names.compare(left.name, right.name);
      if (a == null) return 1;
      if (b == null) return -1;
      const diff =
        typeof a === 'string' && typeof b === 'string'
          ? names.compare(a, b) * dir
          : ((a as number) - (b as number)) * dir;
      return diff !== 0 ? diff : names.compare(left.name, right.name);
    });
  }, [players, sort]);

  const toggleSort = (column: ColumnDef) => {
    setSort((current) =>
      current.id === column.id
        ? { desc: !current.desc, id: column.id }
        : { desc: Boolean(column.sortDescFirst), id: column.id },
    );
  };

  return (
    <div className="overflow-x-auto">
      <table className="table table-sm [&_td]:px-2 [&_th]:px-2">
        <thead>
          <tr>
            {COLUMNS.map((column) => {
              const isSorted = sort.id === column.id;
              return (
                <th
                  aria-sort={isSorted ? (sort.desc ? 'descending' : 'ascending') : undefined}
                  className={cx(column.numeric && 'text-right')}
                  key={column.id}
                >
                  <button
                    className={cx('link link-hover', isSorted && 'font-semibold text-primary')}
                    onClick={() => toggleSort(column)}
                    title={t('stats.sortBy', { column: t(column.title ?? column.label) })}
                    type="button"
                  >
                    {t(column.label)}
                    {isSorted ? (sort.desc ? ' ↓' : ' ↑') : null}
                  </button>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {sortedPlayers.map((player) => (
            <tr key={player.player_id}>
              {COLUMNS.map((column) => (
                <td
                  className={cx(
                    column.numeric && 'text-right font-mono tabular-nums',
                    column.id === 'name' && 'font-semibold',
                  )}
                  key={column.id}
                >
                  {column.render(player)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The players' totals over the tournament's published maps with statistics. */
export function StatsSection({ tournamentId }: { tournamentId: number }) {
  const { t } = useTranslation();
  const leaderboard = useQuery({
    ...getPlayerStatsApiTournamentsTournamentIdPlayerStatsGetOptions({
      path: { tournament_id: tournamentId },
    }),
    // Like the Details pages, it follows a live event.
    refetchInterval: 30_000,
  });

  return (
    <Surface>
      <SurfaceHeading title={t('stats.title')} />
      {leaderboard.isPending ? (
        <p className="text-sm text-base-content/75">{t('stats.loading')}</p>
      ) : leaderboard.isError ? (
        <p className="text-sm text-error" role="alert">
          {t('stats.loadFailed')} {getErrorMessage(leaderboard.error)}
        </p>
      ) : leaderboard.data.data.players.length === 0 ? (
        <p className="text-sm text-base-content/75">{t('stats.none')}</p>
      ) : (
        <>
          <p className="text-sm text-base-content/75">{t('stats.help')}</p>
          <Leaderboard players={leaderboard.data.data.players} />
          <p className="text-xs text-base-content/75">{t('series.adrNote')}</p>
        </>
      )}
    </Surface>
  );
}
