/*
 * Per-match operational extras for organizers: custom match duration/margin timing overrides
 * and the match result correction history (audit log with organizer names and reasons).
 */

import { useMutation, useQuery } from '@tanstack/react-query';
import { useState } from 'react';

import * as OpenApi from '../../openapi';
import {
  getMatchChangesApiTournamentsTournamentIdMatchesMatchIdChangesGetOptions,
  updateMatchByIdApiTournamentsTournamentIdMatchesMatchIdPutMutation,
} from '../../openapi/@tanstack/react-query.gen';
import { getErrorMessage } from '../errors';
import { formatDateTime } from '../format';
import { useOrganizerTranslation } from '../organizer-locales';

type Match = OpenApi.MatchWithDetails | OpenApi.MatchWithDetailsDefinitive;

function MatchTimingEditor({ match, tournamentId }: { match: Match; tournamentId: number }) {
  const { t } = useOrganizerTranslation();
  const [duration, setDuration] = useState<string>(
    match.custom_duration_minutes != null ? String(match.custom_duration_minutes) : '',
  );
  const [margin, setMargin] = useState<string>(
    match.custom_margin_minutes != null ? String(match.custom_margin_minutes) : '',
  );

  const saveTiming = useMutation({
    ...updateMatchByIdApiTournamentsTournamentIdMatchesMatchIdPutMutation(),
    meta: { successMessage: t('matchExtras.timingSaved') },
  });

  return (
    <div className="flex flex-wrap items-end gap-2 rounded-field border border-base-300 bg-base-100 p-2.5 text-xs">
      <label className="flex flex-col gap-1">
        <span className="text-base-content/75">{t('matchExtras.customDuration')}</span>
        <input
          className="input input-xs w-28 font-mono"
          min={1}
          onChange={(event) => setDuration(event.target.value)}
          placeholder={t('matchExtras.defaultMinutes', { minutes: match.duration_minutes })}
          type="number"
          value={duration}
        />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-base-content/75">{t('matchExtras.customMargin')}</span>
        <input
          className="input input-xs w-28 font-mono"
          min={0}
          onChange={(event) => setMargin(event.target.value)}
          placeholder={t('matchExtras.defaultMinutes', { minutes: match.margin_minutes })}
          type="number"
          value={margin}
        />
      </label>
      <button
        className="btn btn-soft btn-xs"
        disabled={saveTiming.isPending}
        onClick={() =>
          saveTiming.mutate({
            body: {
              custom_duration_minutes: duration.trim() === '' ? null : Number(duration),
              custom_margin_minutes: margin.trim() === '' ? null : Number(margin),
              expected_revision: match.revision,
              score_only: false,
              scoreless_result: match.scoreless_result,
              stage_item_input1_score: match.stage_item_input1_score,
              stage_item_input2_score: match.stage_item_input2_score,
            },
            path: { match_id: match.id, tournament_id: tournamentId },
          })
        }
        type="button"
      >
        {saveTiming.isPending ? t('common.saving') : t('common.save')}
      </button>
    </div>
  );
}

function MatchHistoryList({ matchId, tournamentId }: { matchId: number; tournamentId: number }) {
  const { t } = useOrganizerTranslation();
  const changes = useQuery(
    getMatchChangesApiTournamentsTournamentIdMatchesMatchIdChangesGetOptions({
      path: { match_id: matchId, tournament_id: tournamentId },
    }),
  );

  if (changes.isPending) {
    return <p className="text-xs text-base-content/75">{t('matchExtras.historyLoading')}</p>;
  }
  if (changes.isError) {
    return (
      <p className="text-xs text-error" role="alert">
        {getErrorMessage(changes.error)}
      </p>
    );
  }
  if (changes.data.data.length === 0) {
    return <p className="text-xs text-base-content/75">{t('matchExtras.historyEmpty')}</p>;
  }

  const formatSide = (score1: number | null, score2: number | null, mapName: string | null) =>
    score1 == null || score2 == null
      ? t('matchExtras.historyUnplayed')
      : [mapName, `${score1}-${score2}`].filter(Boolean).join(' ');

  return (
    <ul className="space-y-1.5 rounded-field border border-base-300 bg-base-100 p-2.5 text-xs">
      {changes.data.data.map((entry) => (
        <li
          className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 border-b border-base-300/70 pb-1.5 last:border-b-0 last:pb-0"
          key={entry.id}
        >
          <span className="font-mono text-base-content">
            {entry.game_number != null ? `G${entry.game_number}: ` : ''}
            {formatSide(entry.before_score1, entry.before_score2, entry.before_map_name)}
            {' -> '}
            {formatSide(entry.after_score1, entry.after_score2, entry.after_map_name)}
            {entry.reason ? (
              <span className="ml-2 font-sans text-base-content/80">"{entry.reason}"</span>
            ) : null}
          </span>
          <span className="text-base-content/75">
            {entry.user_name ?? t('matchExtras.historySystem')} · {formatDateTime(entry.created)}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Compact toolbar for custom match timing and correction audit history. */
export function MatchExtrasBar({ match, tournamentId }: { match: Match; tournamentId: number }) {
  const { t } = useOrganizerTranslation();
  const [showTiming, setShowTiming] = useState(false);
  const [showHistory, setShowHistory] = useState(false);

  return (
    <div className="space-y-2 pt-1">
      <div className="flex flex-wrap items-center gap-2">
        <button
          aria-expanded={showTiming}
          className="btn btn-ghost btn-xs text-base-content/80"
          onClick={() => setShowTiming((value) => !value)}
          type="button"
        >
          {t('matchExtras.timing')}
          {match.custom_duration_minutes != null || match.custom_margin_minutes != null ? ' *' : ''}
        </button>
        <button
          aria-expanded={showHistory}
          className="btn btn-ghost btn-xs text-base-content/80"
          onClick={() => setShowHistory((value) => !value)}
          type="button"
        >
          {t('matchExtras.history')}
        </button>
      </div>
      {showTiming ? (
        <MatchTimingEditor
          key={`${match.id}:${match.custom_duration_minutes}:${match.custom_margin_minutes}`}
          match={match}
          tournamentId={tournamentId}
        />
      ) : null}
      {showHistory ? <MatchHistoryList matchId={match.id} tournamentId={tournamentId} /> : null}
    </div>
  );
}
