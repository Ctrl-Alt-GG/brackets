/*
 * Where organizers enter a series game by game: each game's final score, map (with autocomplete
 * from the tournament's MatchZy map pool), optional change reason, and MatchZy statistics file.
 */

import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation } from '@tanstack/react-query';
import { useId, useRef, useState } from 'react';
import { useWatch } from 'react-hook-form';
import { z } from 'zod';

import * as OpenApi from '../../openapi';
import {
  confirmMatchzyGameApiTournamentsTournamentIdMatchesMatchIdGamesGameNumberMatchzyConfirmPostMutation,
  getMatchMatchzyApiTournamentsTournamentIdMatchesMatchIdMatchzyGetQueryKey,
  getMatchzySettingsApiTournamentsTournamentIdMatchzyGetQueryKey,
  removeMatchzyStatsApiTournamentsTournamentIdMatchesMatchIdGamesGameNumberStatsDeleteMutation,
  retractMatchGameApiTournamentsTournamentIdMatchesMatchIdGamesGameNumberDeleteMutation,
  saveMatchGameApiTournamentsTournamentIdMatchesMatchIdGamesGameNumberPutMutation,
  updateMatchByIdApiTournamentsTournamentIdMatchesMatchIdPutMutation,
  updateMatchSeriesApiTournamentsTournamentIdMatchesMatchIdSeriesPutMutation,
} from '../../openapi/@tanstack/react-query.gen';
import { zMatchGameBody } from '../../openapi/zod.gen';
import { confirm } from '../confirm';
import { getErrorMessage, getProblem } from '../errors';
import { hasTeam, isBracket, seriesLength, seriesLengths, seriesState } from '../matches';
import { organizerT, useOrganizerTranslation } from '../organizer-locales';
import { queryClient, scoreInvalidations } from '../query-client';
import { acknowledgeInBody, acknowledgeInQuery, withImpactReview } from '../result-review';
import { CS2_ACTIVE_DUTY_MAPS } from '../sections/matchzy-settings';
import { Disclosure, SaveButton } from '../ui';
import { MatchExtrasBar } from './match-extras';
import { MatchZyPanel } from './matchzy-panel';
import { ScoreReview, useScoreDraft } from './score-draft';

type Match = OpenApi.MatchWithDetails | OpenApi.MatchWithDetailsDefinitive;

export type SeriesContext = {
  label1: string;
  label2: string;
  match: Match;
  matchzy: OpenApi.MatchZyWorkspace;
  stageItem: OpenApi.StageItemWithRounds;
  tournamentId: number;
};

function gameSchema(knockout: boolean) {
  return z
    .object({
      map_name: z.string().trim().max(64),
      score1: zMatchGameBody.shape.score1,
      score2: zMatchGameBody.shape.score2,
    })
    .refine((game) => !knockout || game.score1 !== game.score2, {
      error: () => organizerT('series.knockoutNeedsWinner'),
      path: ['score2'],
    });
}

type GameValues = z.input<ReturnType<typeof gameSchema>>;

/** Whether a game has statistics: a confirmed game says so, the next one's may have arrived. */
function hasStatistics(context: SeriesContext, number: number, game?: OpenApi.MatchGame) {
  const run = context.matchzy.runs[String(context.match.id)];
  return game?.has_stats ?? run?.games_with_stats.includes(number) ?? false;
}

/** Map suggestions from cached MatchZy settings/preparation, falling back to CS2 Active Duty. */
function suggestedMaps(context: SeriesContext): string[] {
  const settings = queryClient.getQueryData<OpenApi.MatchZySettingsResponse>(
    getMatchzySettingsApiTournamentsTournamentIdMatchzyGetQueryKey({
      path: { tournament_id: context.tournamentId },
    }),
  );
  if (settings?.data.map_pool.length) return settings.data.map_pool;
  const prep = queryClient.getQueryData<OpenApi.MatchZyPreparationResponse>(
    getMatchMatchzyApiTournamentsTournamentIdMatchesMatchIdMatchzyGetQueryKey({
      path: { match_id: context.match.id, tournament_id: context.tournamentId },
    }),
  );
  if (prep?.data.map_pool.length) return prep.data.map_pool;
  return context.matchzy.enabled ? [...CS2_ACTIVE_DUTY_MAPS] : [];
}

/** A game's score and map, to confirm the next game or correct one, with its statistics. */
function GameForm({
  context,
  game,
  number,
}: {
  context: SeriesContext;
  /** The confirmed game. Without one, the form confirms the next game. */
  game?: OpenApi.MatchGame;
  number: number;
}) {
  const { t } = useOrganizerTranslation();
  const { label1, label2, match, tournamentId } = context;
  const knockout = isBracket(context.stageItem);
  const withStatistics = hasStatistics(context, number, game);
  const values: GameValues = {
    map_name: game?.map_name ?? '',
    score1: game?.score1 ?? 0,
    score2: game?.score2 ?? 0,
  };
  const [file, setFile] = useState<File | null>(null);
  const [reason, setReason] = useState('');
  const mapListId = useId();
  const mapChoices = suggestedMaps(context);
  const form = useScoreDraft({
    resolver: zodResolver(gameSchema(knockout)),
    values,
    revision: match.revision,
    extraDirty: file != null,
  });
  const fileInput = useRef<HTMLInputElement>(null);
  const path = { game_number: number, match_id: match.id, tournament_id: tournamentId };
  const saved = {
    invalidates: scoreInvalidations(tournamentId, match.id, knockout),
    successMessage: t('series.gameSaved', { number }),
  };

  const saveOptions =
    saveMatchGameApiTournamentsTournamentIdMatchesMatchIdGamesGameNumberPutMutation();
  const saveGame = useMutation({
    ...form.saveCallbacks,
    ...saveOptions,
    mutationFn: withImpactReview(saveOptions.mutationFn, acknowledgeInBody),
    meta: saved,
    onSuccess: () => {
      form.saveCallbacks.onSuccess();
      setReason('');
    },
  });
  const confirmOptions =
    confirmMatchzyGameApiTournamentsTournamentIdMatchesMatchIdGamesGameNumberMatchzyConfirmPostMutation();
  const confirmGame = useMutation({
    ...form.saveCallbacks,
    ...confirmOptions,
    mutationFn: withImpactReview(confirmOptions.mutationFn, acknowledgeInBody),
    meta: saved,
    onSuccess: () => {
      form.saveCallbacks.onSuccess();
      // The file is the game's statistics now: another one is chosen afresh.
      setFile(null);
      setReason('');
      if (fileInput.current) fileInput.current.value = '';
    },
  });
  const busy = saveGame.isPending || confirmGame.isPending;
  const fileProblem = getProblem(confirmGame.error);

  const submit = async (entered: GameValues) => {
    if (form.review) return;
    const trimmedReason = reason.trim();
    const score = {
      expected_revision: form.revision,
      map_name: entered.map_name.trim() || null,
      score1: entered.score1,
      score2: entered.score2,
      ...(trimmedReason ? { reason: trimmedReason } : {}),
    };
    if (file == null) {
      saveGame.mutate({ body: score, path });
      return;
    }
    // A file chosen for a game with statistics replaces them, once the organizer agrees.
    if (
      withStatistics &&
      !(await confirm({
        confirmLabel: t('series.replaceStatistics'),
        destructive: true,
        message: t('series.replaceStatisticsQuestion', { number }),
      }))
    ) {
      return;
    }
    confirmGame.mutate({ body: { ...score, file, replace: withStatistics }, path });
  };

  const ready = hasTeam(match.stage_item_input1) && hasTeam(match.stage_item_input2);
  // Files belong to the match's current config, and are only taken while MatchZy is on.
  const offersFiles = context.matchzy.enabled && context.matchzy.runs[String(match.id)] != null;
  const scoreError = form.formState.errors.score2?.message ?? form.formState.errors.score1?.message;

  return (
    <form
      className="space-y-2 rounded-field border border-base-300/70 bg-base-100 px-2.5 py-2.5 sm:px-3"
      onSubmit={form.handleSubmit(submit)}
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span className="text-sm font-semibold">
          {t('series.game', { number })}
          {withStatistics ? (
            <span className="badge badge-soft badge-success badge-xs ml-2">
              {t('series.hasStatistics')}
            </span>
          ) : null}
        </span>
        {/* A team and its score per line on phones. Wider, it reads like a result:
            "Alpha 13 - 7 Bravo". */}
        <div className="grid min-w-0 basis-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 gap-y-1 sm:flex sm:flex-1 sm:basis-auto">
          <span className="truncate text-sm sm:min-w-0 sm:flex-1 sm:text-right">{label1}</span>
          <input
            aria-label={t('score.scoreOf', { team: label1 })}
            className="input input-sm w-14 shrink-0 text-center font-mono"
            disabled={!ready}
            max={1000}
            min={0}
            required
            type="number"
            {...form.register('score1', { valueAsNumber: true })}
          />
          <span aria-hidden="true" className="hidden sm:inline">
            -
          </span>
          <span className="truncate text-sm sm:order-last sm:min-w-0 sm:flex-1">{label2}</span>
          <input
            aria-label={t('score.scoreOf', { team: label2 })}
            className="input input-sm w-14 shrink-0 text-center font-mono"
            disabled={!ready}
            max={1000}
            min={0}
            required
            type="number"
            {...form.register('score2', { valueAsNumber: true })}
          />
        </div>
        <input
          aria-label={t('series.mapName')}
          className="input input-sm w-full font-mono sm:w-36"
          disabled={!ready}
          list={mapChoices.length > 0 ? mapListId : undefined}
          placeholder={t('series.mapName')}
          {...form.register('map_name')}
        />
        {mapChoices.length > 0 ? (
          <datalist id={mapListId}>
            {mapChoices.map((mapName) => (
              <option key={mapName} value={mapName}>
                {mapName}
              </option>
            ))}
          </datalist>
        ) : null}
      </div>
      {game && form.formState.isDirty ? (
        <input
          aria-label={t('matchExtras.reasonLabel')}
          className="input input-xs w-full max-w-md"
          maxLength={200}
          onChange={(event) => setReason(event.target.value)}
          placeholder={t('matchExtras.reasonPlaceholder')}
          value={reason}
        />
      ) : null}
      {offersFiles ? (
        <label className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-base-content/75">
            {withStatistics ? t('series.replaceFile') : t('series.file')}
          </span>
          <input
            accept=".csv,text/csv"
            className="file-input file-input-sm w-full sm:w-auto"
            disabled={!ready || busy}
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            ref={fileInput}
            type="file"
          />
        </label>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <SaveButton
          className="btn-sm"
          dirty={!game || form.formState.isDirty || file != null}
          disabled={!ready || busy || !!form.review}
        >
          {busy ? t('common.saving') : t('series.saveGame')}
        </SaveButton>
        <GameActions
          context={context}
          game={game}
          number={number}
          withStatistics={withStatistics}
        />
      </div>
      {form.review && !busy ? (
        <ScoreReview
          saved={
            game
              ? [game.map_name, `${game.score1}-${game.score2}`].filter(Boolean).join(' ')
              : t('score.unplayed')
          }
          accept={(keep) => {
            if (!keep) {
              setFile(null);
              if (fileInput.current) fileInput.current.value = '';
            }
            form.review?.(keep);
          }}
        />
      ) : null}
      {scoreError ? (
        <p className="text-xs text-error" role="alert">
          {scoreError}
        </p>
      ) : null}
      {fileProblem &&
      (fileProblem.code === 'invalid_stats_file' || fileProblem.code === 'file_too_large') ? (
        <p className="text-xs text-error" role="alert">
          {t('series.fileProblem', { message: getErrorMessage(confirmGame.error) })}
        </p>
      ) : null}
    </form>
  );
}

/** Taking back the last confirmed game, or a game's statistics. */
function GameActions({
  context,
  game,
  number,
  withStatistics,
}: {
  context: SeriesContext;
  /** The confirmed game, if it is one. */
  game?: OpenApi.MatchGame;
  number: number;
  withStatistics: boolean;
}) {
  const { t } = useOrganizerTranslation();
  const { match, tournamentId } = context;
  const path = { game_number: number, match_id: match.id, tournament_id: tournamentId };
  const isLast = game != null && match.games.at(-1)?.game_number === number;
  const retractOptions =
    retractMatchGameApiTournamentsTournamentIdMatchesMatchIdGamesGameNumberDeleteMutation();
  const retract = useMutation({
    ...retractOptions,
    mutationFn: withImpactReview(retractOptions.mutationFn, acknowledgeInQuery),
    meta: {
      invalidates: scoreInvalidations(tournamentId, match.id, isBracket(context.stageItem)),
      successMessage: t('series.gameTakenBack', { number }),
    },
  });
  const removeStatistics = useMutation({
    ...removeMatchzyStatsApiTournamentsTournamentIdMatchesMatchIdGamesGameNumberStatsDeleteMutation(),
    meta: {
      invalidates: scoreInvalidations(tournamentId, match.id, isBracket(context.stageItem)),
      successMessage: t('series.statisticsRemoved', { number }),
    },
  });

  return (
    <>
      {isLast ? (
        <button
          className="btn btn-ghost btn-sm"
          disabled={retract.isPending}
          onClick={async () => {
            if (
              await confirm({
                confirmLabel: t('series.takeBack'),
                destructive: true,
                message: t('series.takeBackQuestion', { number }),
              })
            ) {
              retract.mutate({ path, query: { expected_revision: match.revision } });
            }
          }}
          type="button"
        >
          {t('series.takeBack')}
        </button>
      ) : null}
      {withStatistics ? (
        <button
          className="btn btn-ghost btn-sm"
          disabled={removeStatistics.isPending}
          onClick={async () => {
            if (
              await confirm({
                confirmLabel: t('series.removeStatistics'),
                destructive: true,
                message: t('series.removeStatisticsQuestion', { number }),
              })
            ) {
              removeStatistics.mutate({ path, query: { expected_revision: match.revision } });
            }
          }}
          type="button"
        >
          {t('series.removeStatistics')}
        </button>
      ) : null}
    </>
  );
}

/** A walkover is a win in games, which the series has room for. */
function walkoverSchema(bestOf: number) {
  return z
    .object({
      loserGames: z.int().min(0),
      winner: z.union([z.literal(1), z.literal(2)]),
      winnerGames: z.int(),
    })
    .refine(({ loserGames, winnerGames }) => loserGames < winnerGames && winnerGames <= bestOf, {
      error: () => organizerT('series.walkoverGames', { bestOf }),
      path: ['winnerGames'],
    });
}

/** A result awarded without playing, in games won. */
function WalkoverForm({ context, bestOf }: { bestOf: number; context: SeriesContext }) {
  const { t } = useOrganizerTranslation();
  const { label1, label2, match, tournamentId } = context;
  const form = useScoreDraft({
    revision: match.revision,
    values: { loserGames: 0, winner: 1 as 1 | 2, winnerGames: Math.floor(bestOf / 2) + 1 },
    resolver: zodResolver(walkoverSchema(bestOf)),
  });
  const winner = useWatch({ control: form.control, name: 'winner' });
  const options = updateMatchByIdApiTournamentsTournamentIdMatchesMatchIdPutMutation();
  const award = useMutation({
    ...form.saveCallbacks,
    ...options,
    mutationFn: withImpactReview(options.mutationFn, acknowledgeInBody),
    meta: {
      invalidates: scoreInvalidations(tournamentId, match.id, isBracket(context.stageItem)),
      successMessage: t('series.walkoverAwarded', { team: winner === 1 ? label1 : label2 }),
    },
  });
  const error = form.formState.errors.winnerGames?.message;

  return (
    <form
      className="collapse-content space-y-3"
      onSubmit={form.handleSubmit(
        (entered) =>
          !form.review &&
          award.mutate({
            body: {
              score_only: true,
              expected_revision: form.revision,
              intent: 'walkover',
              stage_item_input1_score:
                entered.winner === 1 ? entered.winnerGames : entered.loserGames,
              stage_item_input2_score:
                entered.winner === 1 ? entered.loserGames : entered.winnerGames,
            },
            path: { match_id: match.id, tournament_id: tournamentId },
          }),
      )}
    >
      <p className="text-sm text-base-content/75">{t('series.walkoverHelp')}</p>
      <div className="flex flex-wrap items-end gap-3">
        <label className="fieldset">
          <span className="fieldset-legend">{t('series.walkoverWinner')}</span>
          <select
            className="select select-sm w-auto"
            {...form.register('winner', { valueAsNumber: true })}
          >
            <option value={1}>{label1}</option>
            <option value={2}>{label2}</option>
          </select>
        </label>
        <label className="fieldset">
          <span className="fieldset-legend">{t('series.winnerGames')}</span>
          <input
            className="input input-sm w-20 font-mono"
            max={bestOf}
            min={1}
            type="number"
            {...form.register('winnerGames', { valueAsNumber: true })}
          />
        </label>
        <label className="fieldset">
          <span className="fieldset-legend">{t('series.loserGames')}</span>
          <input
            className="input input-sm w-20 font-mono"
            max={bestOf - 1}
            min={0}
            type="number"
            {...form.register('loserGames', { valueAsNumber: true })}
          />
        </label>
        <button
          className="btn btn-sm btn-soft"
          disabled={award.isPending || !!form.review}
          type="submit"
        >
          {t('series.award')}
        </button>
      </div>
      {form.review && !award.isPending ? (
        <ScoreReview
          saved={
            match.played
              ? `${match.stage_item_input1_score}-${match.stage_item_input2_score}`
              : t('score.unplayed')
          }
          accept={form.review}
        />
      ) : null}
      {error ? (
        <p className="text-xs text-error" role="alert">
          {error}
        </p>
      ) : null}
    </form>
  );
}

/** The match's own series length, until play starts in it. */
function SeriesLength({ context, locked }: { context: SeriesContext; locked: boolean }) {
  const { t } = useOrganizerTranslation();
  const { match, stageItem, tournamentId } = context;
  const update = useMutation({
    ...updateMatchSeriesApiTournamentsTournamentIdMatchesMatchIdSeriesPutMutation(),
    meta: { successMessage: t('series.lengthSaved') },
  });
  const stageItemLabel = t('series.lengthOption', { count: stageItem.best_of });

  if (locked) {
    return (
      <p className="text-xs text-base-content/75">
        {t('series.lengthKept', { count: seriesLength(match, stageItem) })}
      </p>
    );
  }
  return (
    <label className="flex items-center gap-2 text-xs text-base-content/75">
      {t('series.length')}
      <select
        className="select select-xs w-auto"
        disabled={update.isPending}
        onChange={(event) =>
          update.mutate({
            body: {
              best_of: event.target.value === '' ? null : Number(event.target.value),
              expected_revision: match.revision,
            },
            path: { match_id: match.id, tournament_id: tournamentId },
          })
        }
        value={match.best_of ?? ''}
      >
        <option value="">{t('series.stageItemLength', { label: stageItemLabel })}</option>
        {seriesLengths(stageItem.type).map((length) => (
          <option key={length} value={length}>
            {t('series.lengthOption', { count: length })}
          </option>
        ))}
      </select>
    </label>
  );
}

/** A series, game by game, as organizers enter it. */
export function SeriesEditor(context: SeriesContext) {
  const { t } = useOrganizerTranslation();
  const { match, matchzy, stageItem, tournamentId } = context;
  const bestOf = seriesLength(match, stageItem);
  const state = seriesState(match.games, bestOf);
  const ready = hasTeam(match.stage_item_input1) && hasTeam(match.stage_item_input2);
  const award = match.played && match.games.length === 0;
  const run = matchzy.runs[String(match.id)];
  const locked =
    match.frozen_best_of != null && (match.played || match.games.length > 0 || run != null);
  // Statistics a game server sent for games whose scores aren't in yet.
  const awaitingScore =
    run?.games_with_stats.some(
      (number) => !match.games.some((game) => game.game_number === number),
    ) ?? false;
  const takeBackOptions = updateMatchByIdApiTournamentsTournamentIdMatchesMatchIdPutMutation();
  const takeBackAward = useMutation({
    ...takeBackOptions,
    mutationFn: withImpactReview(takeBackOptions.mutationFn, acknowledgeInBody),
    meta: {
      invalidates: scoreInvalidations(tournamentId, match.id, isBracket(context.stageItem)),
      successMessage: t('series.awardTakenBack'),
    },
  });

  return (
    <div className="space-y-3 rounded-field border border-base-300 bg-base-200 px-2.5 py-3 sm:px-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm">
          {award
            ? t('series.awarded', {
                score1: match.stage_item_input1_score,
                score2: match.stage_item_input2_score,
              })
            : state.decided
              ? t('series.decided', { bestOf, wins1: state.wins1, wins2: state.wins2 })
              : match.games.length > 0
                ? t('series.underway', { bestOf, wins1: state.wins1, wins2: state.wins2 })
                : t('series.notStarted', { bestOf })}
          {awaitingScore ? (
            <span className="badge badge-soft badge-warning badge-sm ml-2">
              {t('series.awaitingScore')}
            </span>
          ) : null}
        </p>
        <SeriesLength context={context} locked={locked} />
      </div>
      {award ? (
        <button
          className="btn btn-ghost btn-sm"
          disabled={takeBackAward.isPending}
          onClick={() =>
            takeBackAward.mutate({
              body: {
                score_only: true,
                expected_revision: match.revision,
                stage_item_input1_score: 0,
                stage_item_input2_score: 0,
              },
              path: { match_id: match.id, tournament_id: tournamentId },
            })
          }
          type="button"
        >
          {t('series.takeBackAward')}
        </button>
      ) : (
        <>
          {Array.from(
            {
              length:
                match.games.length + Number(ready && !state.decided && match.games.length < bestOf),
            },
            (_, index) => (
              <GameForm
                context={context}
                game={match.games[index]}
                key={index + 1}
                number={index + 1}
              />
            ),
          )}
        </>
      )}
      {ready && !award ? (
        <Disclosure
          className="collapse collapse-arrow border border-base-300 bg-base-100"
          summary={<span className="text-sm font-semibold">{t('series.awardWalkover')}</span>}
        >
          <WalkoverForm bestOf={bestOf} context={context} />
        </Disclosure>
      ) : null}
      {matchzy.enabled && ready ? <MatchZyPanel context={context} /> : null}
      <MatchExtrasBar match={match} tournamentId={tournamentId} />
    </div>
  );
}
