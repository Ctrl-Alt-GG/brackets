/*
 * A tournament's MatchZy settings, and the key its game servers send statistics files with.
 */

import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { useWatch } from 'react-hook-form';
import { z } from 'zod';

import * as OpenApi from '../../openapi';
import {
  disableMatchzyApiTournamentsTournamentIdMatchzyDeleteMutation,
  getMatchzyServerKeyApiTournamentsTournamentIdMatchzyServerKeyGetOptions,
  getMatchzySettingsApiTournamentsTournamentIdMatchzyGetOptions,
  rotateMatchzyServerKeyApiTournamentsTournamentIdMatchzyServerKeyPostMutation,
  saveMatchzySettingsApiTournamentsTournamentIdMatchzyPutMutation,
} from '../../openapi/@tanstack/react-query.gen';
import { zMatchZySettingsBody } from '../../openapi/zod.gen';
import { confirm } from '../confirm';
import { organizerT, useOrganizerTranslation } from '../organizer-locales';
import { useSavedForm } from '../saved-form';
import { copyText } from '../share';
import { CheckboxField, Field, SaveButton, SurfaceHeading } from '../ui';
import { cx } from '../utils';

/** Official Counter-Strike 2 Active Duty competitive map pool. */
export const CS2_ACTIVE_DUTY_MAPS = [
  'de_ancient',
  'de_anubis',
  'de_dust2',
  'de_inferno',
  'de_mirage',
  'de_nuke',
  'de_train',
] as const;

/** The pool as organizers type it: a map per line. */
function poolLines(text: string) {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
}

const settingsSchema = zMatchZySettingsBody
  .extend({
    // Checked as the API checks the maps it is sent.
    map_pool: z
      .string()
      .refine((text) => zMatchZySettingsBody.shape.map_pool.safeParse(poolLines(text)).success, {
        error: () => organizerT('matchzy.mapPoolHint'),
      }),
  })
  .refine((settings) => !settings.wingman || settings.players_per_team <= 2, {
    error: () => organizerT('matchzy.wingmanSize'),
    path: ['players_per_team'],
  });

type SettingsValues = z.input<typeof settingsSchema>;

function CopyableValue({ label, value }: { label: string; value: string }) {
  const { t } = useOrganizerTranslation();
  return (
    <Field label={label}>
      <div className="join w-full">
        <input className="input join-item w-full font-mono text-xs" readOnly value={value} />
        <button
          className="btn join-item"
          onClick={() => void copyText(value, t('matchzy.copied'))}
          type="button"
        >
          {t('matchzy.copy')}
        </button>
      </div>
    </Field>
  );
}

function ServerKey({ tournamentId }: { tournamentId: number }) {
  const { t } = useOrganizerTranslation();
  const [shown, setShown] = useState(false);
  const path = { tournament_id: tournamentId };
  const key = useQuery({
    ...getMatchzyServerKeyApiTournamentsTournamentIdMatchzyServerKeyGetOptions({ path }),
    enabled: shown,
    // A credential is fetched when asked for, and not kept around.
    gcTime: 0,
    staleTime: 0,
  });
  const rotate = useMutation({
    ...rotateMatchzyServerKeyApiTournamentsTournamentIdMatchzyServerKeyPostMutation(),
    meta: { successMessage: t('matchzy.rotated') },
  });
  const revealed = rotate.data?.data ?? key.data?.data;

  return (
    <section className="space-y-3 border-t border-base-300 pt-5">
      <h3 className="text-sm font-medium">{t('matchzy.serverKey')}</h3>
      {revealed ? (
        <>
          <p className="text-sm text-base-content/75">
            {t('matchzy.serverKeyHelp', { header: revealed.header })}
          </p>
          <CopyableValue label={revealed.header} value={revealed.key} />
          <CopyableValue label="URL" value={revealed.upload_url} />
        </>
      ) : (
        <button className="btn btn-soft btn-sm" onClick={() => setShown(true)} type="button">
          {t('matchzy.showKey')}
        </button>
      )}
      <button
        className="btn btn-ghost btn-sm"
        disabled={rotate.isPending}
        onClick={async () => {
          if (
            await confirm({
              confirmLabel: t('matchzy.rotate'),
              destructive: true,
              message: t('matchzy.rotateQuestion'),
            })
          ) {
            rotate.mutate({ path });
          }
        }}
        type="button"
      >
        {t('matchzy.rotate')}
      </button>
    </section>
  );
}

function SettingsForm({
  settings,
  tournamentId,
}: {
  settings: OpenApi.MatchZySettings;
  tournamentId: number;
}) {
  const { t } = useOrganizerTranslation();
  const values: SettingsValues = {
    map_pool: settings.map_pool.join('\n'),
    players_per_team: settings.players_per_team,
    side_type: settings.side_type,
    veto_first: settings.veto_first,
    wingman: settings.wingman,
  };
  const form = useSavedForm({ resolver: zodResolver(settingsSchema), values });
  const mapPoolText = useWatch({ control: form.control, name: 'map_pool' }) ?? '';
  const selectedMaps = new Set(poolLines(mapPoolText));
  const path = { tournament_id: tournamentId };
  const save = useMutation({
    ...form.saveCallbacks,
    ...saveMatchzySettingsApiTournamentsTournamentIdMatchzyPutMutation(),
    meta: { successMessage: t('matchzy.saved') },
  });
  const disable = useMutation({
    ...disableMatchzyApiTournamentsTournamentIdMatchzyDeleteMutation(),
    meta: { successMessage: t('matchzy.turnedOff') },
  });
  const { errors } = form.formState;

  const setMapList = (maps: string[]) => {
    form.setValue('map_pool', maps.join('\n'), { shouldDirty: true, shouldValidate: true });
  };

  const toggleMap = (mapName: string) => {
    const current = poolLines(mapPoolText);
    if (current.includes(mapName)) {
      setMapList(current.filter((entry) => entry !== mapName));
    } else {
      setMapList([...current, mapName]);
    }
  };

  return (
    <form
      className="space-y-3"
      onSubmit={form.handleSubmit((entered) =>
        save.mutate({ body: { ...entered, map_pool: poolLines(entered.map_pool) }, path }),
      )}
    >
      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs font-medium text-base-content/75">
            {t('matchzy.quickAddMaps')}
          </span>
          <button
            className="btn btn-soft btn-xs"
            onClick={() => setMapList([...CS2_ACTIVE_DUTY_MAPS])}
            type="button"
          >
            {t('matchzy.activeDutyPreset')}
          </button>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {CS2_ACTIVE_DUTY_MAPS.map((mapName) => {
            const active = selectedMaps.has(mapName);
            return (
              <button
                aria-pressed={active}
                className={cx(
                  'btn btn-xs font-mono',
                  active ? 'btn-primary' : 'btn-outline border-base-300 text-base-content/85',
                )}
                key={mapName}
                onClick={() => toggleMap(mapName)}
                type="button"
              >
                {mapName}
              </button>
            );
          })}
        </div>
      </div>
      <Field
        error={errors.map_pool?.message}
        hint={t('matchzy.mapPoolHint')}
        label={t('matchzy.mapPool')}
      >
        <textarea
          className="textarea min-h-28 w-full font-mono text-sm"
          placeholder={'de_nuke\nde_mirage\nde_inferno'}
          {...form.register('map_pool')}
        />
      </Field>
      <div className="grid gap-x-4 md:grid-cols-2">
        <Field error={errors.players_per_team?.message} label={t('matchzy.playersPerTeam')}>
          <input
            className="input w-full"
            max={5}
            min={1}
            type="number"
            {...form.register('players_per_team', { valueAsNumber: true })}
          />
        </Field>
        <Field label={t('matchzy.vetoFirst')}>
          <select className="select w-full" {...form.register('veto_first')}>
            <option value="team1">{t('matchzy.vetoTeam1')}</option>
            <option value="team2">{t('matchzy.vetoTeam2')}</option>
            <option value="random">{t('matchzy.vetoRandom')}</option>
          </select>
        </Field>
        <Field className="md:col-span-2" label={t('matchzy.sideType')}>
          <select className="select w-full" {...form.register('side_type')}>
            <option value="standard">{t('matchzy.sideStandard')}</option>
            <option value="always_knife">{t('matchzy.sideAlwaysKnife')}</option>
            <option value="never_knife">{t('matchzy.sideNeverKnife')}</option>
            <option value="random">{t('matchzy.sideRandom')}</option>
          </select>
        </Field>
      </div>
      <CheckboxField label={t('matchzy.wingman')} {...form.register('wingman')} />
      <div className="flex flex-wrap gap-2 pt-2">
        <SaveButton dirty={form.formState.isDirty || !settings.enabled} disabled={save.isPending}>
          {settings.enabled ? t('matchzy.save') : t('matchzy.saveAndEnable')}
        </SaveButton>
        {settings.enabled ? (
          <button
            className="btn btn-ghost"
            disabled={disable.isPending}
            onClick={async () => {
              if (
                await confirm({
                  confirmLabel: t('matchzy.disable'),
                  destructive: true,
                  message: t('matchzy.disableQuestion'),
                })
              ) {
                disable.mutate({ path });
              }
            }}
            type="button"
          >
            {t('matchzy.disable')}
          </button>
        ) : null}
      </div>
    </form>
  );
}

/** Whether the tournament's matches run on MatchZy servers, and how they are set up there. */
export function MatchZySettingsSection({ tournamentId }: { tournamentId: number }) {
  const { t } = useOrganizerTranslation();
  const settings = useQuery(
    getMatchzySettingsApiTournamentsTournamentIdMatchzyGetOptions({
      path: { tournament_id: tournamentId },
    }),
  );

  return (
    <section className="space-y-3">
      <SurfaceHeading
        actions={
          settings.data ? (
            <span
              className={
                settings.data.data.enabled
                  ? 'badge badge-soft badge-success badge-sm'
                  : 'badge badge-soft badge-sm'
              }
            >
              {settings.data.data.enabled ? t('matchzy.enabled') : t('matchzy.disabled')}
            </span>
          ) : null
        }
        title={t('matchzy.title')}
      />
      <p className="text-sm text-base-content/75">{t('matchzy.help')}</p>
      {settings.data ? (
        <SettingsForm settings={settings.data.data} tournamentId={tournamentId} />
      ) : null}
      {settings.data?.data.enabled ? <ServerKey tournamentId={tournamentId} /> : null}
    </section>
  );
}
