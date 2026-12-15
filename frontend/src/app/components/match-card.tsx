import { lazy, Suspense, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import * as OpenApi from '../../openapi';
import { useTournamentContext } from '../tournament-context';
import type { FlattenedMatch } from '../types';
import { formatMatchTime } from '../format';
import {
  inputLabel,
  inputTeamId,
  isScoredPerGame,
  isSeriesUnderway,
  matchWinner,
  roundName,
  seriesLength,
  seriesState,
  stageItemName,
} from '../matches';
import { matchStatus, type MatchStatus } from '../tournament-rules';
import { cx } from '../utils';
import { TeamLink } from './team-link';

// Players' statistics load when someone opens them.
const ScoreboardDialog = lazy(() =>
  import('./scoreboard').then((module) => ({ default: module.ScoreboardDialog })),
);

const STATUS_BADGES: Record<MatchStatus, string> = {
  awaiting: 'badge-warning',
  finished: 'badge-success',
  live: 'badge-error',
  scheduled: '',
  waiting: 'badge-ghost',
};

function Side({
  input,
  isLoser,
  isMine,
  isWinner,
  score,
  showScore,
  size,
  stageItemsById,
}: {
  input: OpenApi.MatchWithDetails['stage_item_input1'];
  isLoser: boolean;
  isMine: boolean;
  isWinner: boolean;
  score: number;
  showScore: boolean;
  size: 'lg' | 'md';
  stageItemsById: Map<number, OpenApi.StageItemWithRounds>;
}) {
  const { t } = useTranslation();
  return (
    <div
      className={cx(
        'flex items-center justify-between gap-3 rounded-field px-3 py-1.5',
        isWinner && 'bg-success/10',
      )}
    >
      <TeamLink
        className={cx(
          'min-w-0 truncate',
          size === 'lg' ? 'text-xl' : 'text-sm',
          isWinner && 'font-semibold',
          isMine
            ? 'text-accent'
            : isWinner
              ? 'text-base-content'
              : isLoser
                ? 'text-base-content/75'
                : 'text-base-content/95',
        )}
        teamId={inputTeamId(input)}
      >
        {inputLabel(input, stageItemsById, t)}
      </TeamLink>
      <span
        className={cx(
          'shrink-0 font-mono font-semibold tabular-nums',
          size === 'lg' ? 'text-2xl' : 'text-base',
          showScore ? (isWinner ? 'text-success' : 'text-base-content/85') : 'text-base-content/75',
        )}
      >
        {showScore ? score : '-'}
      </span>
    </div>
  );
}

/** A series' games and their scores, such as "de_nuke 13-7 · de_mirage 9-13". */
export function SeriesGames({ entry, className }: { entry: FlattenedMatch; className?: string }) {
  const { t } = useTranslation();
  const { match, stageItem } = entry;
  if (!isScoredPerGame(stageItem)) return null;
  if (match.played && match.games.length === 0) {
    return <p className={cx('text-xs text-base-content/75', className)}>{t('series.walkover')}</p>;
  }
  if (match.games.length === 0) return null;
  return (
    <p className={cx('font-mono text-xs text-base-content/80 tabular-nums', className)}>
      <span className="sr-only">{t('series.games')}: </span>
      {match.games
        .map(
          (game) =>
            `${game.map_name ?? t('series.game', { number: game.game_number })} ${game.score1}-${game.score2}`,
        )
        .join(' · ')}
    </p>
  );
}

/** Opens the players' statistics of a match whose games have some. */
function ScoreboardButton({
  entry,
  stageItemsById,
}: {
  entry: FlattenedMatch;
  stageItemsById: Map<number, OpenApi.StageItemWithRounds>;
}) {
  const { t } = useTranslation();
  const { tournamentId } = useTournamentContext();
  const [open, setOpen] = useState(false);
  const { match } = entry;

  return (
    <>
      <button className="btn btn-ghost btn-xs" onClick={() => setOpen(true)} type="button">
        {t('series.scoreboard')}
      </button>
      {open ? (
        <Suspense fallback={null}>
          <ScoreboardDialog
            matchId={match.id}
            onClose={() => setOpen(false)}
            team1={inputLabel(match.stage_item_input1, stageItemsById, t)}
            team2={inputLabel(match.stage_item_input2, stageItemsById, t)}
            tournamentId={tournamentId}
          />
        </Suspense>
      ) : null}
    </>
  );
}

export function MatchCard({
  editor,
  entry,
  notice,
  showTime = true,
  size = 'md',
  stageItemsById,
}: {
  /** Where an organizer enters the result. It takes the place of the two teams and their score. */
  editor?: ReactNode;
  entry: FlattenedMatch;
  /** A warning for organizers, such as a team that has to be somewhere else at the same time. */
  notice?: ReactNode;
  showTime?: boolean;
  size?: 'lg' | 'md';
  stageItemsById: Map<number, OpenApi.StageItemWithRounds>;
}) {
  const { t } = useTranslation();
  const { isBigScreen, myTeamId } = useTournamentContext();
  const { match, round, stageItem } = entry;
  const status = matchStatus(match);
  const winner = matchWinner(match);
  const bestOf = seriesLength(match, stageItem);
  // A series that is underway shows the games won so far. Another match in progress has no
  // score yet: its 0-0 would read as the score so far.
  const underway = isSeriesUnderway(match);
  const sofar = underway ? seriesState(match.games, bestOf) : null;
  const showScore = status === 'finished' || underway;
  const isMine1 = myTeamId != null && inputTeamId(match.stage_item_input1) === myTeamId;
  const isMine2 = myTeamId != null && inputTeamId(match.stage_item_input2) === myTeamId;

  return (
    <div
      className={cx(
        'card border bg-base-100 p-3.5',
        isMine1 || isMine2 ? 'border-accent/70' : 'border-base-300',
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-base-content/75">
          {stageItemName(stageItem, t)} · {roundName(round, t)}
          {bestOf > 1 ? ` · ${t('series.bestOf', { count: bestOf })}` : null}
        </p>
        <span className={cx('badge badge-soft badge-sm', STATUS_BADGES[status])}>
          {status === 'live' ? (
            <span aria-hidden="true" className="status status-error motion-safe:animate-pulse" />
          ) : null}
          {t(`matchStatus.${status}`)}
        </span>
      </div>

      {editor ? (
        <div className="mt-3">{editor}</div>
      ) : (
        <div className="mt-2.5 space-y-1">
          <Side
            input={match.stage_item_input1}
            isLoser={winner === 2}
            isMine={isMine1}
            isWinner={winner === 1}
            score={sofar?.wins1 ?? match.stage_item_input1_score}
            showScore={showScore}
            size={size}
            stageItemsById={stageItemsById}
          />
          <Side
            input={match.stage_item_input2}
            isLoser={winner === 1}
            isMine={isMine2}
            isWinner={winner === 2}
            score={sofar?.wins2 ?? match.stage_item_input2_score}
            showScore={showScore}
            size={size}
            stageItemsById={stageItemsById}
          />
          {sofar ? <p className="px-3 text-xs text-base-content/75">{t('series.soFar')}</p> : null}
        </div>
      )}
      {editor ? null : (
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 px-3">
          <SeriesGames className={size === 'lg' ? 'text-sm' : undefined} entry={entry} />
          {!isBigScreen && match.games.some((game) => game.has_stats) ? (
            <ScoreboardButton entry={entry} stageItemsById={stageItemsById} />
          ) : null}
        </div>
      )}

      {showTime ? (
        <p className="mt-2.5 text-xs text-base-content/75">
          {formatMatchTime(match.start_time, t)}
        </p>
      ) : null}
      {notice}
    </div>
  );
}
