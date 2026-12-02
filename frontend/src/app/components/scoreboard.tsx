import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import * as OpenApi from '../../openapi';
import { getMatchScoreboardApiTournamentsTournamentIdMatchesMatchIdScoreboardGetOptions } from '../../openapi/@tanstack/react-query.gen';
import { getErrorMessage } from '../errors';
import { formatStatistic } from '../format';
import { Modal } from '../ui';

function PlayersTable({ players }: { players: OpenApi.ScoreboardPlayer[] }) {
  const { t } = useTranslation();
  const columns = [
    ['kills', 'killsLong'],
    ['deaths', 'deathsLong'],
    ['assists', 'assistsLong'],
    ['adr', 'adrLong'],
    ['headshots', 'headshotsLong'],
    ['multiKills', 'multiKillsLong'],
    ['clutches', 'clutchesLong'],
    ['entries', 'entriesLong'],
    ['utilityDamage', 'utilityDamageLong'],
    ['flashed', 'flashedLong'],
  ] as const;

  return (
    <div className="overflow-x-auto">
      {/* Fixed columns line up the tables of a game's sides; phones scroll them sideways. */}
      <table className="table table-sm min-w-[44rem] table-fixed">
        <thead>
          <tr>
            <th className="w-40">{t('series.player')}</th>
            {columns.map(([short, long]) => (
              <th className="text-right" key={short}>
                <abbr className="no-underline" title={t(`series.${long}`)}>
                  {t(`series.${short}`)}
                </abbr>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {players.map((player, index) => (
            <tr key={player.player_id ?? `row-${index}`}>
              <td className="truncate font-medium">{player.name ?? t('series.unmatchedPlayer')}</td>
              <td className="text-right tabular-nums">{player.kills}</td>
              <td className="text-right tabular-nums">{player.deaths}</td>
              <td className="text-right tabular-nums">{player.assists}</td>
              <td className="text-right tabular-nums">{formatStatistic(player.adr)}</td>
              <td className="text-right tabular-nums">
                {formatStatistic(player.headshot_percentage, '%')}
              </td>
              <td className="text-right tabular-nums">
                {[player.enemy2ks, player.enemy3ks, player.enemy4ks, player.enemy5ks].join('/')}
              </td>
              <td className="text-right tabular-nums">
                {player.v1_wins}/{player.v2_wins}
              </td>
              <td className="text-right tabular-nums">{player.entry_wins}</td>
              <td className="text-right tabular-nums">{player.utility_damage}</td>
              <td className="text-right tabular-nums">{player.enemies_flashed}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * The players' statistics of a match's games, which the API keeps ready for everyone who opens
 * them. It opens as a dialog, and loads with it.
 */
export function ScoreboardDialog({
  matchId,
  onClose,
  team1,
  team2,
  tournamentId,
}: {
  matchId: number;
  onClose: () => void;
  team1: string;
  team2: string;
  tournamentId: number;
}) {
  const { t } = useTranslation();
  const scoreboard = useQuery(
    getMatchScoreboardApiTournamentsTournamentIdMatchesMatchIdScoreboardGetOptions({
      path: { match_id: matchId, tournament_id: tournamentId },
    }),
  );
  const sideName = (slot: number | null) =>
    slot === 1 ? team1 : slot === 2 ? team2 : t('series.neitherTeam');

  return (
    <Modal
      boxClassName="max-w-5xl space-y-5"
      closeLabel={t('series.close')}
      labelledBy={`scoreboard-${matchId}`}
      onClose={onClose}
    >
      <h3 className="font-display text-xl font-semibold" id={`scoreboard-${matchId}`}>
        {t('series.scoreboardOf', { team1, team2 })}
      </h3>
      {scoreboard.isPending ? (
        <p className="text-sm text-base-content/70">{t('series.loading')}</p>
      ) : scoreboard.isError ? (
        <p className="text-sm text-error" role="alert">
          {t('series.loadFailed')} {getErrorMessage(scoreboard.error)}
        </p>
      ) : (
        scoreboard.data.data.games.map((game) => (
          <section className="space-y-3" key={game.game_number}>
            <h4 className="font-semibold">
              {[
                t('series.game', { number: game.game_number }),
                game.map_name,
                `${team1} ${game.score1}–${game.score2} ${team2}`,
              ]
                .filter(Boolean)
                .join(' · ')}
            </h4>
            {game.has_stats ? (
              game.sides
                .filter((side) => side.players.length > 0)
                .map((side) => (
                  <div className="space-y-1" key={side.slot ?? 'neither'}>
                    <p className="text-sm text-base-content/70">{sideName(side.slot)}</p>
                    <PlayersTable players={side.players} />
                  </div>
                ))
            ) : (
              <p className="text-sm text-base-content/70">{t('series.noStats')}</p>
            )}
          </section>
        ))
      )}
      <p className="text-xs text-base-content/70">{t('series.adrNote')}</p>
      <div className="modal-action">
        <button className="btn" onClick={onClose} type="button">
          {t('series.close')}
        </button>
      </div>
    </Modal>
  );
}
