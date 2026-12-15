import type { TFunction } from 'i18next';
import { Trans, useTranslation } from 'react-i18next';

import * as OpenApi from '../../openapi';
import { BigScreenLink } from '../components/big-screen';
import { TeamLink } from '../components/team-link';
import { useTournamentContext } from '../tournament-context';
import {
  formatGameScoreDifference,
  formatPoints,
  formatScoreDifference,
  pointsLabel,
  pointsPhrase,
} from '../format';
import { isBracket, stageItemName, stageItemStandings, stageName, stageTypeName } from '../matches';
import { cx } from '../utils';
import { Surface, SurfaceHeading } from '../ui';

/** How the teams of a group earn their place, in a few words next to its table. */
function pointsRule(
  stageItem: OpenApi.StageItemWithRounds,
  rankings: OpenApi.Ranking[],
  t: TFunction,
) {
  if (stageItem.type === 'SWISS') return t('standings.swissRule');

  const ranking = rankings.find((candidate) => candidate.id === stageItem.ranking_id);
  if (!ranking) return t('standings.pointsRule');
  const points = {
    draw: formatPoints(ranking.draw_points),
    loss: formatPoints(ranking.loss_points),
    win: formatPoints(ranking.win_points),
  };
  return ranking.add_score_points
    ? t('standings.ruleWithScores', points)
    : t('standings.rule', points);
}

function ColumnHeading({ long, short }: { long: string; short: string }) {
  return (
    <th className="text-right">
      <abbr className="no-underline sm:hidden" title={long}>
        {short}
      </abbr>
      <span className="hidden sm:inline">{long}</span>
    </th>
  );
}

export function StandingsSection({
  bigScreenPath,
  compact,
  rankings,
  stages,
  standings,
  teamMap,
}: {
  bigScreenPath?: string;
  compact?: boolean;
  rankings: OpenApi.Ranking[];
  stages: OpenApi.StageWithStageItems[];
  standings: OpenApi.TournamentDetails['standings'];
  teamMap: Map<number, OpenApi.TournamentTeamWithPlayers>;
}) {
  const { t } = useTranslation();
  const { myTeamId } = useTournamentContext();
  // Results are kept per stage item, and teams only compete for a place within their own group.
  // Knockout brackets have no table: the Bracket page shows them.
  const tables = stages.flatMap((stage) =>
    stage.stage_items
      .filter((stageItem) => !isBracket(stageItem))
      .map((stageItem) => ({ entries: stageItemStandings(stageItem, standings), stage, stageItem }))
      .filter(({ entries }) => entries.length > 0),
  );

  return (
    <div className="space-y-6">
      <Surface>
        <SurfaceHeading
          actions={bigScreenPath ? <BigScreenLink to={bigScreenPath} /> : null}
          title={t('tournament.standings')}
        />
        {tables.length === 0 ? (
          <p className="text-sm text-base-content/75">{t('standings.none')}</p>
        ) : null}
        {tables.map(({ entries, stage, stageItem }) => {
          // The rounds of games count once the table has games, also while they even out.
          const hasGames = entries.some(({ standing }) => standing.games_played > 0);
          return (
            <section
              className="scroll-mt-6 space-y-3"
              id={`stage-item-${stageItem.id}`}
              key={stageItem.id}
            >
              <div>
                <h3 className="text-lg font-semibold">{stageItemName(stageItem, t)}</h3>
                <p className="text-sm text-base-content/75">
                  {stageName(stage, t)} · {stageTypeName(stageItem, t)}
                  {compact ? null : ` · ${pointsRule(stageItem, rankings, t)}`}
                </p>
              </div>
              {compact ? (
                <div className="grid gap-2.5">
                  {entries.map(({ input, standing }, index) => (
                    <div
                      className={cx(
                        'grid grid-cols-[auto_1fr_auto] items-center gap-4 rounded-box border bg-base-100 px-4 py-3',
                        input.team_id === myTeamId ? 'border-accent/70' : 'border-base-300',
                      )}
                      key={input.id}
                    >
                      <p className="min-w-10 text-center font-mono text-2xl font-semibold tabular-nums">
                        {index + 1}
                      </p>
                      <p className="truncate font-display text-xl font-semibold">
                        {input.team.name}
                      </p>
                      <p className="text-right text-base text-base-content/85">
                        <Trans
                          components={{ wins: <span className="font-semibold text-success" /> }}
                          i18nKey="standings.compactRecord"
                          values={{
                            draws: standing.draws,
                            losses: standing.losses,
                            wins: standing.wins,
                          }}
                        />{' '}
                        ·{' '}
                        <span className="font-mono font-semibold text-base-content tabular-nums">
                          {pointsPhrase(stageItem, standing.points, t)}
                        </span>
                      </p>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="overflow-x-auto">
                  {/* Narrow cells on phones, so that the points don't end up off-screen. */}
                  <table className="table [&_td]:px-2 [&_th]:px-2 sm:[&_td]:px-3 sm:[&_th]:px-3">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th>{t('standings.team')}</th>
                        <th className="hidden lg:table-cell">{t('standings.players')}</th>
                        <ColumnHeading
                          long={t('standings.played')}
                          short={t('standings.playedShort')}
                        />
                        <ColumnHeading long={t('standings.won')} short={t('standings.wonShort')} />
                        <ColumnHeading
                          long={t('standings.drawn')}
                          short={t('standings.drawnShort')}
                        />
                        <ColumnHeading
                          long={t('standings.lost')}
                          short={t('standings.lostShort')}
                        />
                        <th className="text-right" title={t('standings.scoreDifference')}>
                          +/-
                        </th>
                        {/* Phones leave it out, so that the points stay on screen. */}
                        {hasGames ? (
                          <th
                            className="hidden text-right sm:table-cell"
                            title={t('standings.gameScoreDifference')}
                          >
                            {t('standings.rounds')}
                          </th>
                        ) : null}
                        <th className="text-right">{pointsLabel(stageItem, t)}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {entries.map(({ input, standing }, index) => (
                        <tr
                          className={cx(input.team_id === myTeamId && 'bg-accent/10')}
                          key={input.id}
                        >
                          <td className="font-mono text-base-content/75 tabular-nums">
                            {index + 1}
                          </td>
                          <td className="font-semibold">
                            <TeamLink teamId={input.team_id}>{input.team.name}</TeamLink>
                          </td>
                          <td className="hidden text-base-content/75 lg:table-cell">
                            {teamMap
                              .get(input.team_id)
                              ?.players.map((player) => player.name)
                              .join(', ') || '-'}
                          </td>
                          <td className="text-right font-mono tabular-nums">
                            {standing.wins + standing.draws + standing.losses}
                          </td>
                          <td className="text-right font-mono tabular-nums">{standing.wins}</td>
                          <td className="text-right font-mono tabular-nums">{standing.draws}</td>
                          <td className="text-right font-mono tabular-nums">{standing.losses}</td>
                          <td
                            className="text-right font-mono tabular-nums"
                            title={t('standings.scores', {
                              conceded: standing.score_against,
                              scored: standing.score_for,
                            })}
                          >
                            <span>{formatScoreDifference(standing)}</span>{' '}
                            <span className="ml-1 hidden text-xs text-base-content/75 sm:inline">
                              ({standing.score_for}:{standing.score_against})
                            </span>
                          </td>
                          {hasGames ? (
                            <td
                              className="hidden text-right font-mono tabular-nums sm:table-cell"
                              title={t('standings.gameScores', {
                                conceded: standing.game_score_against,
                                games: standing.games_played,
                                scored: standing.game_score_for,
                              })}
                            >
                              <span>{formatGameScoreDifference(standing)}</span>{' '}
                              <span className="ml-1 text-xs text-base-content/75">
                                ({standing.game_score_for}:{standing.game_score_against})
                              </span>
                            </td>
                          ) : null}
                          <td className="text-right font-mono font-semibold tabular-nums">
                            {formatPoints(standing.points)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          );
        })}
      </Surface>
      {!compact && tables.length > 0 ? (
        <p className="px-1 text-sm text-base-content/75">{t('standings.tiebreaks')}</p>
      ) : null}
    </div>
  );
}
