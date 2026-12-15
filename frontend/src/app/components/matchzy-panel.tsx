/*
 * Preparing a match for a MatchZy server: what its config lists, inline SteamID completion for
 * missing players, and issuing/copying server configs.
 */

import { useMutation, useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { toast } from 'sonner';

import * as OpenApi from '../../openapi';
import {
  getMatchMatchzyApiTournamentsTournamentIdMatchesMatchIdMatchzyGetOptions,
  issueMatchzyRunApiTournamentsTournamentIdMatchesMatchIdMatchzyRunsPostMutation,
  updatePlayerApiPlayersPlayerIdPutMutation,
} from '../../openapi/@tanstack/react-query.gen';
import { confirm } from '../confirm';
import { getErrorMessage } from '../errors';
import { formatDateTime } from '../format';
import { useOrganizerTranslation } from '../organizer-locales';
import { copyText, saveFile } from '../share';
import { Disclosure } from '../ui';
import type { SeriesContext } from './series-editor';

function InlineSteamIdRow({ player }: { player: OpenApi.MatchZyMissingPlayer }) {
  const { t } = useOrganizerTranslation();
  const [steamId, setSteamId] = useState('');
  const save = useMutation({
    ...updatePlayerApiPlayersPlayerIdPutMutation(),
    meta: { successMessage: t('roster.playerSaved') },
    onSuccess: () => setSteamId(''),
  });

  return (
    <div className="flex flex-wrap items-center gap-2 pt-1">
      <span className="min-w-24 text-xs font-medium text-base-content">{player.name}</span>
      <input
        aria-label={`${player.name} ${t('roster.steamId')}`}
        className="input input-xs flex-1 font-mono"
        onChange={(event) => setSteamId(event.target.value)}
        placeholder={t('matchzy.inlineSteamIdPlaceholder')}
        value={steamId}
      />
      <button
        className="btn btn-soft btn-xs"
        disabled={save.isPending || steamId.trim() === ''}
        onClick={() =>
          save.mutate({
            body: { name: player.name, steam_id64: steamId.trim() },
            path: { player_id: player.player_id },
          })
        }
        type="button"
      >
        {save.isPending ? t('common.saving') : t('matchzy.saveSteamId')}
      </button>
    </div>
  );
}

function TeamPreview({ team }: { team: OpenApi.MatchZyTeam }) {
  const { t } = useOrganizerTranslation();
  const names = (players: string[]) => (players.length ? players.join(', ') : t('matchzy.nobody'));

  return (
    <div className="space-y-1.5 text-sm">
      <p className="font-semibold">{t('matchzy.team', { name: team.name, slot: team.slot })}</p>
      {team.label !== team.name ? (
        <p className="text-base-content/75">{t('matchzy.onServer', { label: team.label })}</p>
      ) : null}
      <p>{t('matchzy.listed', { players: names(team.players.map((player) => player.name)) })}</p>
      {team.missing_steam_ids.length > 0 ? (
        <div className="space-y-1 rounded-field border border-warning/40 bg-warning/10 p-2">
          <p className="text-xs font-medium text-warning">
            {t('matchzy.missingSteamIds', { players: names(team.missing_steam_ids) })}
          </p>
          {team.missing_steam_id_players.map((player) => (
            <InlineSteamIdRow key={player.player_id} player={player} />
          ))}
        </div>
      ) : null}
      {team.reserves.length > 0 ? (
        <p className="text-base-content/75">
          {t('matchzy.reserves', { players: names(team.reserves) })}
        </p>
      ) : null}
    </div>
  );
}

function CurrentRun({
  context,
  preparation,
  run,
}: {
  context: SeriesContext;
  preparation: OpenApi.MatchZyPreparation;
  run: OpenApi.MatchZyRun;
}) {
  const { t } = useOrganizerTranslation();
  const path = {
    match_id: context.match.id,
    run_id: run.run_id,
    tournament_id: context.tournamentId,
  };
  const replace = useMutation({
    ...issueMatchzyRunApiTournamentsTournamentIdMatchesMatchIdMatchzyRunsPostMutation(),
    onSuccess: (data) => toast.success(t('matchzy.replaced', { run: data.data.run_id })),
  });

  const copyCommand = async () => {
    try {
      const { data } =
        await OpenApi.getMatchzyCommandApiTournamentsTournamentIdMatchesMatchIdMatchzyRunsRunIdCommandGet(
          { path, throwOnError: true },
        );
      await copyText(data.data.command, t('matchzy.copied'));
    } catch (error) {
      toast.error(getErrorMessage(error));
    }
  };
  const download = async () => {
    try {
      const { data } =
        await OpenApi.downloadMatchzyConfigApiTournamentsTournamentIdMatchesMatchIdMatchzyRunsRunIdConfigGet(
          { path, throwOnError: true },
        );
      saveFile(
        new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }),
        `match_${run.run_id}.json`,
      );
    } catch (error) {
      toast.error(getErrorMessage(error));
    }
  };

  return (
    <div className="space-y-2 rounded-field border border-base-300 bg-base-100 p-3 text-sm">
      <p className="font-semibold">
        {t('matchzy.config', { run: run.run_id, time: formatDateTime(run.created) })}
      </p>
      <p className="text-base-content/75">
        {run.loadable ? t('matchzy.loadable') : t('matchzy.closed')}
      </p>
      {run.roster_changes.length > 0 ? (
        <div className="text-warning">
          <p>{t('matchzy.outdated')}</p>
          <ul className="list-disc pl-5">
            {run.roster_changes.map((change) => (
              <li key={`${change.slot}:${change.name}:${change.in_config}`}>
                {t(change.in_config ? 'matchzy.inConfig' : 'matchzy.notInConfig', {
                  name: change.name,
                  slot: change.slot,
                })}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="flex flex-wrap gap-2">
        {run.loadable ? (
          <button className="btn btn-soft btn-sm" onClick={() => void copyCommand()} type="button">
            {t('matchzy.copyCommand')}
          </button>
        ) : null}
        <button className="btn btn-ghost btn-sm" onClick={() => void download()} type="button">
          {t('matchzy.downloadConfig')}
        </button>
        {run.loadable && preparation.digest ? (
          <button
            className="btn btn-ghost btn-sm"
            disabled={replace.isPending}
            onClick={async () => {
              if (
                await confirm({
                  confirmLabel: t('matchzy.replace'),
                  destructive: true,
                  message: t('matchzy.replaceQuestion'),
                })
              ) {
                replace.mutate({
                  body: { expected_digest: preparation.digest ?? '', replace: true },
                  path: { match_id: context.match.id, tournament_id: context.tournamentId },
                });
              }
            }}
            type="button"
          >
            {t('matchzy.replace')}
          </button>
        ) : null}
      </div>
    </div>
  );
}

function PanelContent({ context }: { context: SeriesContext }) {
  const { t } = useOrganizerTranslation();
  const path = { match_id: context.match.id, tournament_id: context.tournamentId };
  const preparation = useQuery(
    getMatchMatchzyApiTournamentsTournamentIdMatchesMatchIdMatchzyGetOptions({ path }),
  );
  const issue = useMutation({
    ...issueMatchzyRunApiTournamentsTournamentIdMatchesMatchIdMatchzyRunsPostMutation(),
    onSuccess: (data) => toast.success(t('matchzy.prepared', { run: data.data.run_id })),
  });

  if (preparation.isPending) {
    return <p className="text-sm text-base-content/75">{t('matchzy.loading')}</p>;
  }
  if (preparation.isError) {
    return (
      <p className="text-sm text-error" role="alert">
        {t('matchzy.loadFailed')} {getErrorMessage(preparation.error)}
      </p>
    );
  }
  const prepared = preparation.data.data;
  const current = prepared.current_run;

  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        {prepared.teams.map((team) => (
          <TeamPreview key={team.slot} team={team} />
        ))}
      </div>
      {prepared.problems.length > 0 && current == null ? (
        <ul className="alert alert-warning alert-soft list-disc pl-8 text-sm" role="alert">
          {prepared.problems.map((problem) => (
            <li key={problem.code + problem.message}>{problem.message}</li>
          ))}
        </ul>
      ) : null}
      {prepared.notices
        .filter((notice) => notice.code !== 'missing_steam_ids')
        .map((notice) => (
          <p className="text-sm text-base-content/75" key={notice.code}>
            {notice.message}
          </p>
        ))}
      {current ? (
        <CurrentRun context={context} preparation={prepared} run={current} />
      ) : (
        <button
          className="btn btn-primary btn-sm"
          disabled={prepared.digest == null || issue.isPending}
          onClick={() =>
            issue.mutate({ body: { expected_digest: prepared.digest ?? '', replace: false }, path })
          }
          type="button"
        >
          {issue.isPending ? t('matchzy.preparing') : t('matchzy.prepare')}
        </button>
      )}
    </div>
  );
}

/**
 * The match's game server: what its config lists, and the config issued for it. It loads when
 * the organizer first opens it.
 */
export function MatchZyPanel({ context }: { context: SeriesContext }) {
  const { t } = useOrganizerTranslation();

  return (
    <Disclosure
      className="collapse collapse-arrow border border-base-300 bg-base-100"
      summary={<span className="text-sm font-semibold">{t('matchzy.panel')}</span>}
    >
      <div className="collapse-content">
        <PanelContent context={context} />
      </div>
    </Disclosure>
  );
}
