import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation } from '@tanstack/react-query';
import { useState } from 'react';
import { useWatch } from 'react-hook-form';

import * as OpenApi from '../../openapi';
import { updateMatchByIdApiTournamentsTournamentIdMatchesMatchIdPutMutation } from '../../openapi/@tanstack/react-query.gen';
import { zMatchBody } from '../../openapi/zod.gen';
import { hasTeam } from '../matches';
import { useOrganizerTranslation } from '../organizer-locales';
import { scoreInvalidations } from '../query-client';
import { acknowledgeInBody, withImpactReview } from '../result-review';
import { SaveButton } from '../ui';
import { MatchExtrasBar } from './match-extras';
import { ScoreReview, useScoreDraft } from './score-draft';

type Match = OpenApi.MatchWithDetails | OpenApi.MatchWithDetailsDefinitive;

const scoresSchema = zMatchBody.pick({
  stage_item_input1_score: true,
  stage_item_input2_score: true,
});

/**
 * Where an organizer enters the result of a match.
 *
 * Saving 0-0 means "not played yet", which is also how a wrong result is taken back. A match
 * that really ended 0-0 is recorded with the extra button, where the format allows a draw.
 */
export function ScoreForm({
  allowsDraw,
  label1,
  label2,
  match,
  tournamentId,
}: {
  /** Knockout matches need a winner. */
  allowsDraw: boolean;
  label1: string;
  label2: string;
  match: Match;
  tournamentId: number;
}) {
  const { t } = useOrganizerTranslation();
  const ready = hasTeam(match.stage_item_input1) && hasTeam(match.stage_item_input2);
  const [draw, setDraw] = useState(false);
  const [reason, setReason] = useState('');
  const form = useScoreDraft({
    revision: match.revision,
    extraDirty: draw,
    resolver: zodResolver(scoresSchema),
    values: {
      stage_item_input1_score: match.stage_item_input1_score,
      stage_item_input2_score: match.stage_item_input2_score,
    },
  });
  const [score1, score2] = useWatch({
    control: form.control,
    name: ['stage_item_input1_score', 'stage_item_input2_score'],
  });
  const options = updateMatchByIdApiTournamentsTournamentIdMatchesMatchIdPutMutation();
  const save = useMutation({
    ...form.saveCallbacks,
    ...options,
    onSuccess() {
      form.saveCallbacks.onSuccess();
      setDraw(false);
      setReason('');
    },
    // A correction can take back what followed from the result: the organizer sees that first.
    mutationFn: withImpactReview(options.mutationFn, acknowledgeInBody),
    meta: {
      invalidates: scoreInvalidations(tournamentId, match.id, !allowsDraw),
      successMessage: t('score.saved', { team1: label1, team2: label2 }),
    },
  });
  const path = { match_id: match.id, tournament_id: tournamentId };
  // The result is saved as an edit of what the organizer saw, so that a change made meanwhile
  // isn't overwritten unseen.
  const intent = {
    score_only: true,
    expected_revision: form.revision,
  };
  const isGoalless = score1 === 0 && score2 === 0;
  const scoreError =
    form.formState.errors.stage_item_input1_score?.message ??
    form.formState.errors.stage_item_input2_score?.message;

  return (
    <div className="space-y-1.5 rounded-field border border-base-300 bg-base-200 px-3 py-2.5">
      <form
        className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-2 sm:grid-cols-[minmax(0,1fr)_auto_auto]"
        onSubmit={form.handleSubmit((scores) => {
          if (!form.review) {
            const trimmedReason = reason.trim();
            save.mutate({
              body: {
                ...intent,
                ...scores,
                scoreless_result: draw && isGoalless,
                ...(trimmedReason ? { reason: trimmedReason } : {}),
              },
              path,
            });
          }
        })}
        title={ready ? undefined : t('score.waiting')}
      >
        <span className="truncate text-sm">{label1}</span>
        <input
          aria-label={t('score.scoreOf', { team: label1 })}
          className="input input-sm w-16 text-center font-mono"
          disabled={!ready}
          max={100000}
          min={0}
          required
          type="number"
          {...form.register('stage_item_input1_score', { valueAsNumber: true })}
        />
        <span className="truncate text-sm">{label2}</span>
        <input
          aria-label={t('score.scoreOf', { team: label2 })}
          className="input input-sm w-16 text-center font-mono"
          disabled={!ready}
          max={100000}
          min={0}
          required
          type="number"
          {...form.register('stage_item_input2_score', { valueAsNumber: true })}
        />
        {/* Below the scores on narrow screens, next to them otherwise. */}
        <SaveButton
          className="btn-sm col-span-2 sm:col-span-1 sm:col-start-3 sm:row-span-2 sm:row-start-1"
          dirty={form.formState.isDirty || draw}
          disabled={!ready || save.isPending || !!form.review}
        >
          {save.isPending ? t('common.saving') : t('common.save')}
        </SaveButton>
        {match.played && form.formState.isDirty ? (
          <input
            aria-label={t('matchExtras.reasonLabel')}
            className="input input-xs col-span-2 w-full sm:col-span-3"
            maxLength={200}
            onChange={(event) => setReason(event.target.value)}
            placeholder={t('matchExtras.reasonPlaceholder')}
            value={reason}
          />
        ) : null}
        {form.review && !save.isPending ? (
          <ScoreReview
            saved={
              match.played
                ? `${match.stage_item_input1_score}-${match.stage_item_input2_score}`
                : t('score.unplayed')
            }
            accept={(keep) => {
              if (!keep) setDraw(false);
              form.review?.(keep);
            }}
          />
        ) : null}
        {scoreError ? (
          <p className="col-span-2 text-xs text-error sm:col-span-3" role="alert">
            {scoreError}
          </p>
        ) : null}
        {ready && allowsDraw && isGoalless ? (
          <p className="col-span-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-base-content/75 sm:col-span-3">
            {draw ? (
              t('score.endedGoalless')
            ) : match.scoreless_result ? (
              t('score.recordedDraw')
            ) : (
              <>
                {t('score.goallessMeansUnplayed')}
                <button
                  className="link"
                  disabled={save.isPending || !!form.review}
                  onClick={() => {
                    setDraw(true);
                    save.mutate({
                      body: {
                        ...intent,
                        scoreless_result: true,
                        stage_item_input1_score: 0,
                        stage_item_input2_score: 0,
                      },
                      path,
                    });
                  }}
                  type="button"
                >
                  {t('score.endedGoalless')}
                </button>
              </>
            )}
          </p>
        ) : null}
      </form>
      <MatchExtrasBar match={match} tournamentId={tournamentId} />
    </div>
  );
}
