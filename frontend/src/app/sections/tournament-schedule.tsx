import { useMemo, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';

import * as OpenApi from '../../openapi';
import {
  delayScheduleApiTournamentsTournamentIdDelaySchedulePostMutation,
  scheduleMatchesApiTournamentsTournamentIdScheduleMatchesPostMutation,
} from '../../openapi/@tanstack/react-query.gen';
import { BigScreenLink } from '../components/big-screen';
import { MatchCard } from '../components/match-card';
import { MatchScoreEditor } from '../components/match-score-editor';
import { useTournamentContext } from '../tournament-context';
import type { FlattenedMatch } from '../types';
import { formatMatchTime } from '../format';
import { involvesTeam, stageItemName } from '../matches';
import { isInProgress, matchStatus } from '../tournament-rules';
import { cx, groupBy } from '../utils';
import { Disclosure, Surface, SurfaceHeading } from '../ui';

/** Names of a tournament's teams and players, for the notices about its conflicts. */
type Participants = {
  players: Map<number, string>;
  teams: Map<number, string>;
};

type ScheduleFilter = 'all' | 'mine' | 'live' | 'upcoming' | 'completed';

/** Why a match's team, or players of it, would have to be in two places at once. */
function ConflictNotice({
  conflicts,
  participants,
  tournamentId,
}: {
  conflicts: OpenApi.ScheduleConflict[];
  participants: Participants;
  tournamentId: number;
}) {
  const { t } = useTranslation();

  return (
    <ul className="mt-3 space-y-1 text-xs text-warning">
      {conflicts.map((conflict) => {
        const team = participants.teams.get(conflict.team_id) ?? '';
        const tournament = conflict.other_tournament_name;
        return (
          <li key={`${conflict.team_id}:${conflict.other_match_id}`}>
            {conflict.player_ids.length > 0
              ? t('workspace.conflictPlayers', {
                  count: conflict.player_ids.length,
                  players: conflict.player_ids
                    .map((playerId) => participants.players.get(playerId))
                    .join(', '),
                  team,
                  tournament,
                })
              : conflict.other_tournament_id === tournamentId
                ? t('workspace.conflictHere', { team })
                : t('workspace.conflictElsewhere', { team, tournament })}
          </li>
        );
      })}
    </ul>
  );
}

/** Matches sorted by time, grouped under the time they start. */
function TimeSlots({
  conflicts,
  entries,
  maxSlots,
  participants,
  size = 'md',
  stageItemsById,
  tournamentId,
}: {
  /** The conflicts of each match, by match id, for organizers. */
  conflicts?: Map<number, OpenApi.ScheduleConflict[]>;
  entries: FlattenedMatch[];
  maxSlots?: number;
  participants?: Participants;
  size?: 'lg' | 'md';
  stageItemsById: Map<number, OpenApi.StageItemWithRounds>;
  /** Set for organizers, who enter the results on the matches. */
  tournamentId?: number;
}) {
  const { t } = useTranslation();
  const slots = groupBy(entries, (entry) => entry.match.start_time ?? '');

  return (
    <div className="space-y-5">
      {[...slots.entries()].slice(0, maxSlots).map(([startTime, slotEntries]) => (
        <section className="space-y-2.5" key={startTime || 'unscheduled'}>
          <h3 className={cx('font-display font-semibold', size === 'lg' ? 'text-2xl' : 'text-lg')}>
            {formatMatchTime(startTime || null, t)}
          </h3>
          <div
            className={cx(
              'grid gap-3',
              size === 'lg' ? 'lg:grid-cols-2 2xl:grid-cols-3' : 'md:grid-cols-2 xl:grid-cols-3',
            )}
          >
            {slotEntries.map((entry) => {
              const matchConflicts = conflicts?.get(entry.match.id);
              return (
                <MatchCard
                  editor={
                    // A match is played once both teams are known.
                    tournamentId != null && matchStatus(entry.match) !== 'waiting' ? (
                      <MatchScoreEditor
                        match={entry.match}
                        stageItem={entry.stageItem}
                        stageItemsById={stageItemsById}
                        tournamentId={tournamentId}
                      />
                    ) : undefined
                  }
                  entry={entry}
                  key={entry.match.id}
                  notice={
                    matchConflicts && participants && tournamentId != null ? (
                      <ConflictNotice
                        conflicts={matchConflicts}
                        participants={participants}
                        tournamentId={tournamentId}
                      />
                    ) : undefined
                  }
                  showTime={false}
                  size={size}
                  stageItemsById={stageItemsById}
                />
              );
            })}
          </div>
        </section>
      ))}
    </div>
  );
}

/**
 * For an event that runs late: moves what is still to come, without doing the sums. The round
 * being played, which is the latest one with a result, stays where it is.
 */
function DelayForm({ tournamentId }: { tournamentId: number }) {
  const { t } = useTranslation();
  const [minutes, setMinutes] = useState(15);
  const delay = useMutation({
    ...delayScheduleApiTournamentsTournamentIdDelaySchedulePostMutation(),
    meta: { successMessage: t('workspace.scheduleMoved') },
  });
  const move = (sign: 1 | -1) =>
    delay.mutate({ body: { minutes: sign * minutes }, path: { tournament_id: tournamentId } });

  return (
    <div className="flex flex-wrap items-end gap-3 rounded-box border border-base-300 bg-base-100 p-3.5">
      <label className="fieldset p-0">
        <span className="fieldset-legend">{t('workspace.runningLate')}</span>
        <span className="flex flex-wrap items-center gap-2 text-sm">
          <Trans
            components={{
              minutes: (
                <input
                  aria-label={t('workspace.minutesToMove')}
                  className="input input-sm w-20 text-center font-mono"
                  max={1440}
                  min={1}
                  onChange={(event) => setMinutes(event.target.valueAsNumber)}
                  type="number"
                  value={Number.isNaN(minutes) ? '' : minutes}
                />
              ),
            }}
            i18nKey="workspace.moveBy"
          />
        </span>
      </label>
      <button
        className="btn btn-soft btn-sm"
        disabled={delay.isPending || !(minutes > 0)}
        onClick={() => move(1)}
        type="button"
      >
        {t('workspace.later')}
      </button>
      <button
        className="btn btn-ghost btn-sm"
        disabled={delay.isPending || !(minutes > 0)}
        onClick={() => move(-1)}
        type="button"
      >
        {t('workspace.earlier')}
      </button>
    </div>
  );
}

export function ScheduleSection({
  bigScreenPath,
  matches,
  stageItemsById,
  workspace,
}: {
  bigScreenPath: string;
  matches: FlattenedMatch[];
  stageItemsById: Map<number, OpenApi.StageItemWithRounds>;
  workspace: Pick<
    OpenApi.TournamentWorkspace,
    'tournament' | 'conflicts' | 'players' | 'teams'
  > | null;
}) {
  const { t } = useTranslation();
  const { myTeamId } = useTournamentContext();
  const [filter, setFilter] = useState<ScheduleFilter>('all');
  const [stageItemFilter, setStageItemFilter] = useState<string>('all');

  const activeFilter: ScheduleFilter = filter === 'mine' && myTeamId == null ? 'all' : filter;

  const conflictsByMatch = workspace
    ? groupBy(workspace.conflicts, (conflict) => conflict.match_id)
    : undefined;
  const participants = workspace
    ? {
        players: new Map(workspace.players.map((player) => [player.id, player.name])),
        teams: new Map(workspace.teams.map((team) => [team.id, team.name])),
      }
    : undefined;
  const recalculate = useMutation({
    ...scheduleMatchesApiTournamentsTournamentIdScheduleMatchesPostMutation(),
    meta: { successMessage: t('workspace.timesRecalculated') },
  });

  const stageItemOptions = useMemo(() => {
    const seen = new Map<number, OpenApi.StageItemWithRounds>();
    for (const entry of matches) {
      if (!seen.has(entry.stageItem.id)) seen.set(entry.stageItem.id, entry.stageItem);
    }
    return [...seen.values()];
  }, [matches]);

  const stageScopedMatches = useMemo(
    () =>
      stageItemFilter === 'all'
        ? matches
        : matches.filter((entry) => String(entry.stageItem.id) === stageItemFilter),
    [matches, stageItemFilter],
  );

  const upcoming = stageScopedMatches.filter(({ match }) => matchStatus(match) !== 'finished');
  const liveNow = stageScopedMatches.filter(({ match }) => isInProgress(matchStatus(match)));
  // The latest results are the interesting ones, so finished matches run backwards.
  const finished = stageScopedMatches
    .filter(({ match }) => matchStatus(match) === 'finished')
    .toReversed();

  const filteredSingleList = useMemo(() => {
    if (activeFilter === 'mine' && myTeamId != null) {
      return stageScopedMatches.filter(({ match }) => involvesTeam(match, myTeamId));
    }
    if (activeFilter === 'live') return liveNow;
    if (activeFilter === 'upcoming') {
      return upcoming.filter(({ match }) => !isInProgress(matchStatus(match)));
    }
    if (activeFilter === 'completed') return finished;
    return null;
  }, [activeFilter, finished, liveNow, myTeamId, stageScopedMatches, upcoming]);

  const filterButtons: Array<{ id: ScheduleFilter; label: string; count?: number }> = [
    { id: 'all', label: t('schedule.filterAll') },
    ...(myTeamId != null ? [{ id: 'mine' as const, label: t('schedule.filterMyTeam') }] : []),
    { count: liveNow.length, id: 'live', label: t('schedule.filterLive') },
    { id: 'upcoming', label: t('schedule.filterUpcoming') },
    { count: finished.length, id: 'completed', label: t('schedule.filterCompleted') },
  ];

  return (
    <Surface>
      <SurfaceHeading
        actions={
          <div className="flex flex-wrap gap-2">
            {workspace ? (
              <button
                className="btn btn-soft btn-sm"
                disabled={recalculate.isPending}
                onClick={() =>
                  recalculate.mutate({ path: { tournament_id: workspace.tournament.id } })
                }
                type="button"
              >
                {t('workspace.recalculateTimes')}
              </button>
            ) : null}
            <BigScreenLink to={bigScreenPath} />
          </div>
        }
        title={t('tournament.schedule')}
      />
      {workspace ? (
        <>
          <p className="text-sm text-base-content/75">{t('workspace.scheduleHelp')}</p>
          {workspace.conflicts.length > 0 ? (
            <p className="alert alert-warning alert-soft text-sm" role="status">
              {t('workspace.conflictsHelp')}
            </p>
          ) : null}
          {upcoming.length > 0 ? <DelayForm tournamentId={workspace.tournament.id} /> : null}
        </>
      ) : null}

      {matches.length > 0 ? (
        <div
          aria-label={t('schedule.filtersLabel')}
          className="sticky top-0 z-10 -mx-1 flex flex-wrap items-center justify-between gap-2 bg-base-200/95 px-1 py-2"
          role="region"
        >
          <div className="flex flex-nowrap items-center gap-1.5 overflow-x-auto pb-0.5">
            {filterButtons.map((item) => (
              <button
                aria-pressed={activeFilter === item.id}
                className={cx(
                  'btn btn-xs shrink-0 whitespace-nowrap',
                  activeFilter === item.id ? 'btn-primary' : 'btn-ghost text-base-content/80',
                )}
                key={item.id}
                onClick={() => setFilter(item.id)}
                type="button"
              >
                {item.label}
                {item.count != null && item.count > 0 ? (
                  <span className="ml-1 font-mono text-[11px] opacity-80">{item.count}</span>
                ) : null}
              </button>
            ))}
          </div>
          {stageItemOptions.length > 1 ? (
            <select
              aria-label={t('schedule.filterStageAll')}
              className="select select-xs w-auto max-w-full"
              onChange={(event) => setStageItemFilter(event.target.value)}
              value={stageItemFilter}
            >
              <option value="all">{t('schedule.filterStageAll')}</option>
              {stageItemOptions.map((item) => (
                <option key={item.id} value={String(item.id)}>
                  {stageItemName(item, t)}
                </option>
              ))}
            </select>
          ) : null}
        </div>
      ) : null}

      {matches.length === 0 ? (
        <p className="text-sm text-base-content/75">{t('schedule.noneScheduled')}</p>
      ) : filteredSingleList != null ? (
        filteredSingleList.length === 0 ? (
          <p className="text-sm text-base-content/75">{t('schedule.noFilterMatches')}</p>
        ) : (
          <TimeSlots
            conflicts={conflictsByMatch}
            entries={filteredSingleList}
            participants={participants}
            stageItemsById={stageItemsById}
            tournamentId={workspace?.tournament.id}
          />
        )
      ) : (
        <>
          {upcoming.length === 0 ? (
            <p className="text-sm text-base-content/75">{t('schedule.allFinished')}</p>
          ) : (
            <TimeSlots
              conflicts={conflictsByMatch}
              entries={upcoming}
              participants={participants}
              stageItemsById={stageItemsById}
              tournamentId={workspace?.tournament.id}
            />
          )}
          {finished.length > 0 ? (
            <Disclosure
              className="collapse collapse-arrow border border-base-300 bg-base-100"
              open={upcoming.length === 0}
              summary={
                <span className="font-semibold">
                  {t('schedule.finishedMatches', { count: finished.length })}
                </span>
              }
            >
              <div className="collapse-content">
                <TimeSlots
                  conflicts={conflictsByMatch}
                  entries={finished}
                  participants={participants}
                  stageItemsById={stageItemsById}
                  tournamentId={workspace?.tournament.id}
                />
              </div>
            </Disclosure>
          ) : null}
        </>
      )}
    </Surface>
  );
}

/** The next three time slots in large print, for a 1080p screen at the venue. */
export function BigScreenSchedule({
  matches,
  stageItemsById,
}: {
  matches: FlattenedMatch[];
  stageItemsById: Map<number, OpenApi.StageItemWithRounds>;
}) {
  const { t } = useTranslation();
  const upcoming = matches.filter(({ match }) => matchStatus(match) !== 'finished');

  return (
    <Surface>
      <SurfaceHeading title={t('tournament.nowAndNext')} />
      {upcoming.length === 0 ? (
        <p className="text-lg text-base-content/80">{t('schedule.allFinished')}</p>
      ) : (
        <TimeSlots entries={upcoming} maxSlots={3} size="lg" stageItemsById={stageItemsById} />
      )}
    </Surface>
  );
}
