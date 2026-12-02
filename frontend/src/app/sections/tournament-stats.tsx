import { useQuery } from '@tanstack/react-query';
import {
  createColumnHelper,
  createSortedRowModel,
  FlexRender,
  metaHelper,
  rowSortingFeature,
  tableFeatures,
  useTable,
  type SortFn,
} from '@tanstack/react-table';
import type { ParseKeys } from 'i18next';
import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import * as OpenApi from '../../openapi';
import { getPlayerStatsApiTournamentsTournamentIdPlayerStatsGetOptions } from '../../openapi/@tanstack/react-query.gen';
import { TeamLink } from '../components/team-link';
import { getErrorMessage } from '../errors';
import { formatStatistic } from '../format';
import { Surface, SurfaceHeading } from '../ui';
import { cx } from '../utils';

type Player = OpenApi.LeaderboardPlayer;

/** A column's heading, its full name where the heading abbreviates it, and whether it counts. */
type ColumnHeading = { label: ParseKeys; numeric?: boolean; title?: ParseKeys };

const features = tableFeatures({
  columnMeta: metaHelper<ColumnHeading>(),
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
});
const helper = createColumnHelper<typeof features, Player>();

const names = new Intl.Collator(undefined, { sensitivity: 'base' });
/** Names in alphabetical order, whatever their case. */
const byName: SortFn<typeof features, Player> = (rowA, rowB, id) =>
  names.compare(String(rowA.getValue(id)), String(rowB.getValue(id)));

type Total =
  | 'clutch_wins'
  | 'deaths'
  | 'enemy4ks'
  | 'enemy5ks'
  | 'entry_wins'
  | 'games'
  | 'kills'
  | 'rounds';

/** A total, highest first when it is first sorted by. */
function total(key: Total, heading: ColumnHeading) {
  return helper.accessor(key, { meta: { ...heading, numeric: true }, sortDescFirst: true });
}

/**
 * An average, which has no value without what it is taken over, such as K/D without deaths.
 * Those come last, whichever way the column is sorted.
 */
function average(key: 'adr' | 'headshot_percentage' | 'kd', heading: ColumnHeading, unit = '') {
  return helper.accessor((player) => player[key] ?? undefined, {
    cell: (info) => formatStatistic(info.getValue() ?? null, unit),
    id: key,
    meta: { ...heading, numeric: true },
    sortDescFirst: true,
    sortUndefined: 'last',
  });
}

const columns = helper.columns([
  helper.accessor('name', { meta: { label: 'series.player' }, sortFn: byName }),
  helper.accessor((player) => player.team_name ?? undefined, {
    cell: ({ row: { original } }) =>
      original.team_id == null ? (
        '—'
      ) : (
        <TeamLink teamId={original.team_id}>{original.team_name}</TeamLink>
      ),
    id: 'team_name',
    meta: { label: 'stats.team' },
    sortFn: byName,
    sortUndefined: 'last',
  }),
  total('games', { label: 'stats.maps' }),
  total('rounds', { label: 'stats.rounds' }),
  total('kills', { label: 'series.kills', title: 'series.killsLong' }),
  total('deaths', { label: 'series.deaths', title: 'series.deathsLong' }),
  average('kd', { label: 'stats.kd', title: 'stats.kdLong' }),
  average('adr', { label: 'series.adr', title: 'series.adrLong' }),
  average('headshot_percentage', { label: 'series.headshots', title: 'series.headshotsLong' }, '%'),
  total('enemy4ks', { label: 'stats.fourKills' }),
  total('enemy5ks', { label: 'stats.fiveKills' }),
  total('clutch_wins', { label: 'stats.clutchWins', title: 'stats.clutchWinsLong' }),
  total('entry_wins', { label: 'series.entries', title: 'series.entriesLong' }),
]);

/** Best average damage first. A column's heading sorts by it; equal values keep name order. */
function Leaderboard({ players }: { players: Player[] }) {
  const { t } = useTranslation();
  const data = useMemo(
    () => players.toSorted((left, right) => names.compare(left.name, right.name)),
    [players],
  );
  const table = useTable({
    columns,
    data,
    enableSortingRemoval: false,
    features,
    initialState: { sorting: [{ desc: true, id: 'adr' }] },
  });

  return (
    <div className="overflow-x-auto">
      <table className="table table-sm [&_td]:px-2 [&_th]:px-2">
        <thead>
          {table.getHeaderGroups().map((group) => (
            <tr key={group.id}>
              {group.headers.map((header) => {
                const { label, numeric, title } = header.column.columnDef.meta ?? {};
                const sorted = header.column.getIsSorted();
                return (
                  <th
                    aria-sort={
                      sorted === 'desc' ? 'descending' : sorted === 'asc' ? 'ascending' : undefined
                    }
                    className={cx(numeric && 'text-right')}
                    key={header.id}
                  >
                    <button
                      className={cx('link link-hover', sorted && 'font-semibold')}
                      onClick={header.column.getToggleSortingHandler()}
                      title={label && t('stats.sortBy', { column: t(title ?? label) })}
                      type="button"
                    >
                      {label && t(label)}
                      {sorted === 'desc' ? ' ↓' : sorted === 'asc' ? ' ↑' : null}
                    </button>
                  </th>
                );
              })}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => (
            <tr key={row.original.player_id}>
              {row.getAllCells().map((cell) => (
                <td
                  className={cx(
                    cell.column.columnDef.meta?.numeric && 'text-right tabular-nums',
                    cell.column.id === 'name' && 'font-semibold',
                  )}
                  key={cell.id}
                >
                  <FlexRender cell={cell} />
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
        <p className="text-sm text-base-content/70">{t('stats.loading')}</p>
      ) : leaderboard.isError ? (
        <p className="text-sm text-error" role="alert">
          {t('stats.loadFailed')} {getErrorMessage(leaderboard.error)}
        </p>
      ) : leaderboard.data.data.players.length === 0 ? (
        <p className="text-sm text-base-content/70">{t('stats.none')}</p>
      ) : (
        <>
          <p className="text-sm text-base-content/70">{t('stats.help')}</p>
          <Leaderboard players={leaderboard.data.data.players} />
          <p className="text-xs text-base-content/70">{t('series.adrNote')}</p>
        </>
      )}
    </Surface>
  );
}
