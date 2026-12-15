import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation } from '@tanstack/react-query';
import { useWatch, type UseFormRegisterReturn } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router';

import { useSavedForm } from '../saved-form';
import * as OpenApi from '../../openapi';
import {
  activateNextStageApiTournamentsTournamentIdStagesActivatePostMutation,
  createStageApiTournamentsTournamentIdStagesPostMutation,
  createStageItemApiTournamentsTournamentIdStageItemsPostMutation,
  deleteStageApiTournamentsTournamentIdStagesStageIdDeleteMutation,
  deleteStageItemApiTournamentsTournamentIdStageItemsStageItemIdDeleteMutation,
  updateStageApiTournamentsTournamentIdStagesStageIdPutMutation,
  updateStageItemApiTournamentsTournamentIdStageItemsStageItemIdPutMutation,
} from '../../openapi/@tanstack/react-query.gen';
import {
  zStageItemCreateBody,
  zStageItemUpdateBody,
  zStageUpdateBody,
} from '../../openapi/zod.gen';
import { useCreateForm } from '../create-form';
import { confirm } from '../confirm';
import { StageItemRounds, stageItemStatus } from './stage-item-rounds';
import { StageItemSlots } from './stage-item-slots';
import { formatPoints, pointsPhrase } from '../format';
import {
  inputLabel,
  isBracket,
  isScored,
  seriesLengths,
  stageItemName,
  stageItemStandings,
  stageName,
  stageTypeName,
} from '../matches';
import { toBracketViewModel } from '../bracket-adapter';
import { BracketViewer } from '../components/bracket-viewer';
import { TeamLink } from '../components/team-link';
import { organizerT, useOrganizerTranslation } from '../organizer-locales';
import { cx } from '../utils';
import { Disclosure, Field, SaveButton, Surface, SurfaceHeading } from '../ui';

function StageForm({
  stage,
  tournament,
}: {
  stage: OpenApi.StageWithStageItems;
  tournament: OpenApi.Tournament;
}) {
  const { t } = useOrganizerTranslation();
  const { t: shared } = useTranslation();
  // A stage the site named is shown with that name in the page's language. It keeps its stored
  // name unless the organizer types another one.
  const shownName = stageName(stage, shared);
  const form = useSavedForm({
    resolver: zodResolver(zStageUpdateBody),
    values: { custom_duration_minutes: stage.custom_duration_minutes, name: shownName },
  });
  const update = useMutation({
    ...form.saveCallbacks,
    ...updateStageApiTournamentsTournamentIdStagesStageIdPutMutation(),
    meta: { successMessage: t('stages.saved') },
  });
  const remove = useMutation({
    ...deleteStageApiTournamentsTournamentIdStagesStageIdDeleteMutation(),
    meta: { successMessage: t('stages.deleted') },
  });
  const path = { stage_id: stage.id, tournament_id: tournament.id };

  return (
    <form
      className="grid items-end gap-x-4 md:grid-cols-[1fr_1fr_auto_auto]"
      onSubmit={form.handleSubmit((body) =>
        update.mutate({
          body: { ...body, name: body.name === shownName ? stage.name : body.name },
          path,
        }),
      )}
    >
      <Field error={form.formState.errors.name?.message} label={t('stages.stageName')}>
        <input className="input w-full" {...form.register('name')} />
      </Field>
      <Field
        error={form.formState.errors.custom_duration_minutes?.message}
        label={t('common.matchDuration')}
      >
        <input
          className="input w-full"
          min={1}
          placeholder={t('stages.tournamentDefault', { minutes: tournament.duration_minutes })}
          type="number"
          {...form.register('custom_duration_minutes', {
            setValueAs: (value) => (value === '' || value == null ? null : Number(value)),
          })}
        />
      </Field>
      <SaveButton className="mb-1" dirty={form.formState.isDirty} disabled={update.isPending}>
        {t('stages.save')}
      </SaveButton>
      <button
        className="btn btn-error btn-soft mb-1"
        disabled={remove.isPending}
        onClick={async () => {
          if (
            await confirm({
              confirmLabel: t('stages.delete'),
              destructive: true,
              message: t('stages.deleteQuestion', { name: shownName }),
            })
          ) {
            remove.mutate({ path });
          }
        }}
        type="button"
      >
        {t('stages.delete')}
      </button>
    </form>
  );
}

// A bracket halves every round, so it starts from a power of two.
const SINGLE_ELIMINATION_TEAM_COUNTS = [2, 4, 8, 16, 32];

const newStageItemSchema = zStageItemCreateBody
  .refine(
    (body) =>
      body.type !== 'SINGLE_ELIMINATION' ||
      SINGLE_ELIMINATION_TEAM_COUNTS.includes(body.team_count),
    {
      error: () =>
        organizerT('validation.bracketSizes', {
          counts: SINGLE_ELIMINATION_TEAM_COUNTS.join(', '),
        }),
      path: ['team_count'],
    },
  )
  .refine((body) => body.type !== 'SINGLE_ELIMINATION' || (body.best_of ?? 1) % 2 === 1, {
    error: () => organizerT('stages.knockoutBestOf'),
    path: ['best_of'],
  });

/** The fields of a stage item's series: how many games a match has, and how it is scored. */
function SeriesFields({
  bestOf,
  locked = false,
  scoringMode,
  type,
}: {
  bestOf: UseFormRegisterReturn<'best_of'>;
  /** Matches of the stage item are being played or prepared, so their scoring stays. */
  locked?: boolean;
  scoringMode: UseFormRegisterReturn<'scoring_mode'>;
  type: OpenApi.StageType;
}) {
  const { t } = useOrganizerTranslation();
  return (
    <>
      <Field label={t('stages.bestOf')}>
        <select className="select w-full" {...bestOf}>
          {seriesLengths(type).map((length) => (
            <option key={length} value={length}>
              {t('stages.bestOfOption', { count: length })}
            </option>
          ))}
        </select>
      </Field>
      <Field label={t('stages.scoring')}>
        <select className="select w-full" disabled={locked} {...scoringMode}>
          <option value="DIRECT">{t('stages.scoringDirect')}</option>
          <option value="PER_GAME">{t('stages.scoringPerGame')}</option>
        </select>
      </Field>
    </>
  );
}

/** The bracket size closest to the number of teams the organizer had in mind. */
function nearestBracketSize(teamCount: number) {
  return SINGLE_ELIMINATION_TEAM_COUNTS.reduce((nearest, count) =>
    Math.abs(count - teamCount) < Math.abs(nearest - teamCount) ? count : nearest,
  );
}

function NewStageItemForm({
  matchzyEnabled,
  rankings,
  stageId,
  tournamentId,
}: {
  /** When MatchZy is enabled, default new stage items to PER_GAME scoring. */
  matchzyEnabled: boolean;
  rankings: OpenApi.Ranking[];
  stageId: number;
  tournamentId: number;
}) {
  const { t } = useOrganizerTranslation();
  const { t: shared } = useTranslation();
  const form = useCreateForm({
    defaultValues: {
      best_of: 1,
      name: '',
      ranking_id: rankings[0]?.id ?? null,
      scoring_mode: (matchzyEnabled ? 'PER_GAME' : 'DIRECT') as OpenApi.ScoringMode,
      stage_id: stageId,
      team_count: 8,
      type: 'ROUND_ROBIN' as OpenApi.StageType,
    },
    resolver: zodResolver(newStageItemSchema),
  });
  const create = useMutation({
    ...createStageItemApiTournamentsTournamentIdStageItemsPostMutation(),
    meta: { successMessage: t('stages.itemCreated') },
  });
  const type = useWatch({ control: form.control, name: 'type' });

  return (
    <form
      className="collapse-content grid items-end gap-x-4 md:grid-cols-4"
      onSubmit={form.submitWith((body) =>
        create.mutateAsync({
          body: { ...body, name: body.name?.trim() || null },
          path: { tournament_id: tournamentId },
        }),
      )}
    >
      <fieldset className="contents" disabled={form.locked}>
        <Field label={t('common.name')}>
          <input
            className="input w-full"
            placeholder={t('stages.namePlaceholder')}
            {...form.register('name')}
          />
        </Field>
        <Field label={t('stages.type')}>
          <select
            className="select w-full"
            {...form.register('type', {
              // The bracket's sizes are the only choices then, so the count becomes one of them.
              onChange: (event: { target: { value: string } }) => {
                if (event.target.value === 'SINGLE_ELIMINATION') {
                  form.setValue('team_count', nearestBracketSize(form.getValues('team_count')), {
                    shouldValidate: true,
                  });
                  // A knockout series has an odd number of games.
                  if ((form.getValues('best_of') ?? 1) % 2 === 0) {
                    form.setValue('best_of', (form.getValues('best_of') ?? 1) + 1);
                  }
                }
              },
            })}
          >
            {(['ROUND_ROBIN', 'SINGLE_ELIMINATION', 'SWISS'] as const).map((stageType) => (
              <option key={stageType} value={stageType}>
                {stageTypeName({ type: stageType }, shared)}
              </option>
            ))}
          </select>
        </Field>
        <Field error={form.formState.errors.team_count?.message} label={t('stages.teamCount')}>
          {type === 'SINGLE_ELIMINATION' ? (
            <select
              className="select w-full"
              {...form.register('team_count', { valueAsNumber: true })}
            >
              {SINGLE_ELIMINATION_TEAM_COUNTS.map((count) => (
                <option key={count} value={count}>
                  {count}
                </option>
              ))}
            </select>
          ) : (
            <input
              className="input w-full"
              max={64}
              min={2}
              required
              type="number"
              {...form.register('team_count', { valueAsNumber: true })}
            />
          )}
        </Field>
        <SeriesFields
          bestOf={form.register('best_of', { valueAsNumber: true })}
          scoringMode={form.register('scoring_mode')}
          type={type}
        />
        {rankings.length > 1 ? (
          <Field label={t('stages.ranking')}>
            <select
              className="select w-full"
              {...form.register('ranking_id', { valueAsNumber: true })}
            >
              {rankings.map((ranking) => (
                <option key={ranking.id} value={ranking.id}>
                  {t('stages.rankingOption', {
                    draw: formatPoints(ranking.draw_points),
                    loss: formatPoints(ranking.loss_points),
                    position: ranking.position + 1,
                    win: formatPoints(ranking.win_points),
                  })}
                </option>
              ))}
            </select>
          </Field>
        ) : null}
        <div className="md:col-span-4">
          <button className="btn btn-primary mt-3" type="submit">
            {t('stages.createItem')}
          </button>
        </div>
      </fieldset>
    </form>
  );
}

const stageItemSchema = zStageItemUpdateBody.required({ best_of: true, scoring_mode: true });

/** Whether matches of the stage item are played or prepared, which keeps how they are scored. */
function scoringIsKept(stageItem: OpenApi.StageItemWithRounds) {
  return stageItem.rounds.some((round) =>
    round.matches.some(
      (match) => match.frozen_best_of != null || match.played || match.games.length > 0,
    ),
  );
}

function StageItemForm({
  fedStageItems,
  stageItem,
  tournamentId,
}: {
  /** The stage items with a slot that takes a team from this one. */
  fedStageItems: OpenApi.StageItemWithRounds[];
  stageItem: OpenApi.StageItemWithRounds;
  tournamentId: number;
}) {
  const { t } = useOrganizerTranslation();
  const { t: shared } = useTranslation();
  const shownName = stageItemName(stageItem, shared);
  const form = useSavedForm({
    resolver: zodResolver(stageItemSchema),
    values: {
      best_of: stageItem.best_of,
      name: shownName,
      scoring_mode: stageItem.scoring_mode,
    },
  });
  const update = useMutation({
    ...form.saveCallbacks,
    ...updateStageItemApiTournamentsTournamentIdStageItemsStageItemIdPutMutation(),
    meta: { successMessage: t('stages.settingsSaved') },
  });
  const remove = useMutation({
    ...deleteStageItemApiTournamentsTournamentIdStageItemsStageItemIdDeleteMutation(),
    meta: { successMessage: t('stages.itemDeleted') },
  });
  const path = { stage_item_id: stageItem.id, tournament_id: tournamentId };

  return (
    <form
      className="space-y-2"
      onSubmit={form.handleSubmit((body) =>
        update.mutate({
          body: { ...body, name: body.name === shownName ? stageItem.name : body.name },
          path,
        }),
      )}
    >
      <div className="grid items-end gap-x-4 md:grid-cols-3">
        <Field error={form.formState.errors.name?.message} label={t('stages.itemName')}>
          <input className="input w-full" {...form.register('name')} />
        </Field>
        <SeriesFields
          bestOf={form.register('best_of', { valueAsNumber: true })}
          locked={scoringIsKept(stageItem)}
          scoringMode={form.register('scoring_mode')}
          type={stageItem.type}
        />
      </div>
      <p className="text-xs text-base-content/75">
        {t('stages.seriesHelp')}
        {scoringIsKept(stageItem) ? ` ${t('stages.scoringLocked')}` : null}
      </p>
      <div className="flex flex-wrap gap-2">
        <SaveButton dirty={form.formState.isDirty} disabled={update.isPending}>
          {t('stages.saveSettings')}
        </SaveButton>
        <button
          className="btn btn-error btn-soft"
          disabled={remove.isPending}
          onClick={async () => {
            const fed = fedStageItems.map((item) => stageItemName(item, shared)).join(', ');
            const question = t('stages.deleteItemQuestion', {
              name: shownName,
            });
            if (
              await confirm({
                confirmLabel: t('stages.deleteItemConfirm'),
                destructive: true,
                message: fed
                  ? `${question} ${t('stages.deleteItemFeeds', { items: fed })}`
                  : question,
              })
            ) {
              remove.mutate({ path });
            }
          }}
          type="button"
        >
          {t('stages.deleteItem')}
        </button>
      </div>
    </form>
  );
}

/** What a stage item has come to so far, as the Details pages show it: its table or its bracket. */
function StageItemOutcome({
  stageItem,
  stageItemsById,
  standings,
  teamMap,
}: {
  stageItem: OpenApi.StageItemWithRounds;
  stageItemsById: Map<number, OpenApi.StageItemWithRounds>;
  standings: OpenApi.TournamentDetails['standings'];
  teamMap: Map<number, OpenApi.TournamentTeamWithPlayers>;
}) {
  const { t } = useTranslation();

  if (isBracket(stageItem)) {
    const bracketData = toBracketViewModel(stageItem, stageItemsById, t);
    return (
      <section className="space-y-3 border-t border-base-300 pt-4">
        <h5 className="font-semibold">{t('tournament.bracket')}</h5>
        {bracketData ? (
          <BracketViewer data={bracketData} />
        ) : (
          <p className="text-sm text-base-content/75">{t('overview.bracketPending')}</p>
        )}
      </section>
    );
  }

  const entries = stageItemStandings(stageItem, standings);
  return (
    <section className="space-y-3 border-t border-base-300 pt-4">
      <h5 className="font-semibold">{t('overview.table')}</h5>
      {entries.length === 0 ? (
        <p className="text-sm text-base-content/75">{t('overview.noTeams')}</p>
      ) : (
        <ol className="divide-y divide-base-300 rounded-field border border-base-300 bg-base-100">
          {entries.map(({ input, standing }, index) => (
            <li
              className="flex items-center justify-between gap-3 px-3 py-2 text-sm"
              key={input.id}
            >
              <span className="flex items-center gap-3">
                <span className="w-5 font-mono text-base-content/75 tabular-nums">{index + 1}</span>
                <TeamLink className="font-medium" teamId={input.team_id}>
                  {teamMap.get(input.team_id)?.name ?? inputLabel(input, stageItemsById, t)}
                </TeamLink>
              </span>
              <span className="font-mono text-xs text-base-content/75 tabular-nums">
                {t('common.record', {
                  draws: standing.draws,
                  losses: standing.losses,
                  wins: standing.wins,
                })}{' '}
                · {pointsPhrase(stageItem, standing.points, t)}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

/** Visual horizontal stepper summarizing every stage, draft rounds, and tie-break warnings. */
function StageStepper({
  activeIndex,
  seedingDecidesCount,
  stages,
}: {
  activeIndex: number;
  seedingDecidesCount: number;
  stages: OpenApi.StageWithStageItems[];
}) {
  const { t } = useOrganizerTranslation();
  const { t: shared } = useTranslation();

  if (stages.length === 0) return null;

  return (
    <ol aria-label={t('stages.pipeline')} className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
      {stages.map((stage, index) => {
        const matches = stage.stage_items.flatMap((item) =>
          item.rounds.filter((round) => !round.is_draft).flatMap((round) => round.matches),
        );
        const played = matches.filter(isScored).length;
        const hasDraft = stage.stage_items.some((item) =>
          item.rounds.some((round) => round.is_draft),
        );
        const isCompleted = activeIndex > index;
        const isCurrent = stage.is_active;

        return (
          <li
            className={cx(
              'rounded-field border px-3 py-2.5 text-sm',
              isCurrent
                ? 'border-accent bg-accent/10'
                : isCompleted
                  ? 'border-success/40 bg-base-100'
                  : 'border-base-300 bg-base-100',
            )}
            key={stage.id}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-mono text-xs text-base-content/75">#{index + 1}</span>
              <span
                className={cx(
                  'badge badge-soft badge-xs',
                  isCurrent ? 'badge-accent' : isCompleted ? 'badge-success' : null,
                )}
              >
                {isCurrent
                  ? t('stages.active')
                  : isCompleted
                    ? t('stages.completed')
                    : t('stages.upcoming')}
              </span>
            </div>
            <p className="mt-1 truncate font-semibold">{stageName(stage, shared)}</p>
            <p className="mt-0.5 font-mono text-xs text-base-content/75 tabular-nums">
              {t('stages.itemCount', { count: stage.stage_items.length })}
              {matches.length > 0 ? ` · ${played}/${matches.length}` : ''}
            </p>
            {hasDraft ? (
              <span className="badge badge-soft badge-info badge-xs mt-1.5">
                {t('stages.draftRoundBadge')}
              </span>
            ) : null}
            {isCurrent && seedingDecidesCount > 0 ? (
              <p className="mt-1.5 text-xs text-warning">
                {t('stages.tieBreakWarning', { count: seedingDecidesCount })}
              </p>
            ) : null}
          </li>
        );
      })}
    </ol>
  );
}

export function StagesSection({ bundle }: { bundle: OpenApi.TournamentWorkspace }) {
  const { t } = useOrganizerTranslation();
  const { t: shared } = useTranslation();
  // A link to a stage item, such as a card of the overview, opens the stage it is in.
  const { hash } = useLocation();
  const focusId = Number(/^#stage-item-(\d+)$/.exec(hash)?.[1]);
  const teamLookup = new Map(bundle.teams.map((team) => [team.id, team] as const));
  const rankings = bundle.rankings.toSorted((left, right) => left.position - right.position);
  const stageItemsById = new Map(
    bundle.stages.flatMap((stage) => stage.stage_items.map((item) => [item.id, item] as const)),
  );
  const path = { tournament_id: bundle.tournament.id };
  const createStage = useMutation({
    ...createStageApiTournamentsTournamentIdStagesPostMutation(),
    meta: { successMessage: t('stages.created') },
  });
  const activateNext = useMutation({
    ...activateNextStageApiTournamentsTournamentIdStagesActivatePostMutation(),
    meta: { successMessage: t('stages.movedForward') },
  });
  const activatePrevious = useMutation({
    ...activateNextStageApiTournamentsTournamentIdStagesActivatePostMutation(),
    meta: { successMessage: t('stages.movedBack') },
  });

  // Stages come in the order they were added, which is the order they are played in.
  const activeIndex = bundle.stages.findIndex((stage) => stage.is_active);
  const activeStage = activeIndex >= 0 ? bundle.stages[activeIndex] : undefined;
  // Before the first stage is activated, "next" starts it, and there is nothing to go back to.
  const hasNextStage = activeIndex < bundle.stages.length - 1;
  const hasPreviousStage = activeIndex > 0;
  const activeMatches = (activeStage?.stage_items ?? []).flatMap((stageItem) =>
    stageItem.rounds.flatMap((round) => round.matches),
  );
  const results = activeMatches.filter(isScored).length;
  const withoutResult = activeMatches.length - results;
  // Going back discards what these matches recorded: results, games and server configs.
  const records = activeMatches.filter(
    (match) =>
      isScored(match) || match.games.length > 0 || bundle.matchzy.runs[String(match.id)] != null,
  ).length;
  // Places that only seeding decided, because the teams are level on every criterion.
  const seedingDecides = Object.values(bundle.next_stage_rankings)
    .flat()
    .flatMap((entry) => (entry.tied_team ? [{ team: entry.team, tiedTeam: entry.tied_team }] : []));

  const goForward = async () => {
    const reasons = [
      // Teams move on by the standings as they are, which an unplayed match would still change.
      ...(activeStage != null && withoutResult > 0
        ? [t('stages.unplayed', { count: withoutResult, stage: stageName(activeStage, shared) })]
        : []),
      ...seedingDecides.map(({ team, tiedTeam }) =>
        t('stages.seedingDecides', { team: team.name, tied: tiedTeam.name }),
      ),
    ];
    if (
      reasons.length > 0 &&
      !(await confirm({
        confirmLabel: t('stages.activateNext'),
        message: (
          <>
            {reasons.map((reason) => (
              <p key={reason}>{reason}</p>
            ))}
            <p>{t('stages.activateNextAnyway')}</p>
          </>
        ),
      }))
    ) {
      return;
    }
    activateNext.mutate({ body: { direction: 'next', discard_results: false }, path });
  };

  const goBack = async () => {
    // Going back releases the teams that advanced, and their results in this stage with them.
    if (
      activeStage != null &&
      records > 0 &&
      !(await confirm({
        confirmLabel: t('stages.goBack'),
        destructive: true,
        message: t('stages.goBackQuestion', {
          count: records,
          stage: stageName(activeStage, shared),
        }),
      }))
    ) {
      return;
    }
    activatePrevious.mutate({
      body: { direction: 'previous', discard_results: records > 0 },
      path,
    });
  };

  return (
    <div className="space-y-6">
      <Surface>
        <SurfaceHeading
          actions={
            <div className="flex flex-wrap gap-2">
              <button
                className="btn btn-primary btn-sm"
                disabled={createStage.isPending}
                onClick={() => createStage.mutate({ path })}
                type="button"
              >
                {t('stages.add')}
              </button>
              <button
                className="btn btn-soft btn-sm"
                disabled={!hasNextStage || activateNext.isPending}
                onClick={() => void goForward()}
                type="button"
              >
                {t('stages.activateNext')}
              </button>
              <button
                className="btn btn-ghost btn-sm"
                disabled={!hasPreviousStage || activatePrevious.isPending}
                onClick={() => void goBack()}
                type="button"
              >
                {t('stages.activatePrevious')}
              </button>
            </div>
          }
          title={shared('workspace.stages')}
        />
        <p className="text-sm text-base-content/75">{t('stages.editorHelp')}</p>
        <StageStepper
          activeIndex={activeIndex}
          seedingDecidesCount={seedingDecides.length}
          stages={bundle.stages}
        />
      </Surface>
      {bundle.stages.map((stage) => (
        <Disclosure
          className="collapse collapse-arrow border border-base-300 bg-base-200"
          key={stage.id}
          open={stage.is_active || stage.stage_items.some((item) => item.id === focusId)}
          summary={
            <>
              <span className="flex flex-wrap items-center gap-2">
                <span
                  className={cx(
                    'badge badge-soft badge-sm',
                    stage.is_active ? 'badge-accent' : null,
                  )}
                >
                  {stage.is_active ? t('stages.active') : t('stages.inactive')}
                </span>
                <span className="text-sm text-base-content/75">
                  {t('stages.itemCount', { count: stage.stage_items.length })}
                </span>
              </span>
              <span className="mt-1.5 block font-display text-xl font-semibold">
                {stageName(stage, shared)}
              </span>
            </>
          }
        >
          <div className="collapse-content space-y-5">
            <StageForm stage={stage} tournament={bundle.tournament} />
            {stage.stage_items.map((stageItem) => (
              <details
                className="collapse collapse-arrow scroll-mt-6 border-t border-base-300 pt-2"
                id={`stage-item-${stageItem.id}`}
                key={stageItem.id}
                open
              >
                <summary className="collapse-title px-1">
                  <span className="badge badge-soft badge-sm">
                    {stageTypeName(stageItem, shared)}
                  </span>
                  <span className="mt-1.5 block text-lg font-semibold">
                    {stageItemName(stageItem, shared)}
                  </span>
                  <span className="mt-0.5 block text-sm text-base-content/75">
                    {stageItemStatus(stageItem, t, shared)}
                  </span>
                </summary>
                <div className="collapse-content space-y-5 px-1">
                  <StageItemForm
                    fedStageItems={[...stageItemsById.values()].filter((other) =>
                      other.inputs.some(
                        (input) => input.winner_from_stage_item_id === stageItem.id,
                      ),
                    )}
                    stageItem={stageItem}
                    tournamentId={bundle.tournament.id}
                  />
                  <StageItemSlots
                    nextStageEntries={bundle.next_stage_rankings[String(stageItem.id)]}
                    options={bundle.available_inputs[String(stage.id)] ?? []}
                    stageItem={stageItem}
                    stageItemsById={stageItemsById}
                    teamLookup={teamLookup}
                    tournamentId={bundle.tournament.id}
                  />
                  <section className="space-y-3 border-t border-base-300 pt-4">
                    <h5 className="font-semibold">{t('stages.rounds')}</h5>
                    <StageItemRounds
                      stageItem={stageItem}
                      stageItemsById={stageItemsById}
                      tournamentId={bundle.tournament.id}
                    />
                  </section>
                  <StageItemOutcome
                    stageItem={stageItem}
                    stageItemsById={stageItemsById}
                    standings={bundle.standings}
                    teamMap={teamLookup}
                  />
                </div>
              </details>
            ))}
            {/* Open while the stage has nothing else: adding a stage item is the next step. */}
            <Disclosure
              className="collapse collapse-arrow border-t border-base-300"
              open={stage.stage_items.length === 0}
              summary={<span className="font-semibold">{t('stages.newItem')}</span>}
            >
              <NewStageItemForm
                matchzyEnabled={bundle.matchzy.enabled}
                rankings={rankings}
                stageId={stage.id}
                tournamentId={bundle.tournament.id}
              />
            </Disclosure>
          </div>
        </Disclosure>
      ))}
    </div>
  );
}
