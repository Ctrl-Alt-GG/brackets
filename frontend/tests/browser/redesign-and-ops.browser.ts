import { expect, test } from '@playwright/test';

import type * as OpenApi from '../../src/openapi';
import { bracket, inputs, match, round, signIn, stage, team, tournamentApi } from './fixtures';

const slots = inputs(4, [1, 2, 3, 4]);

test('mobile bracket switches rounds via tabs and desktop renders SVG connectors', async ({
  page,
}) => {
  const sf = round(41, 3, [match(11, 41, slots[0], slots[1]), match(12, 41, slots[2], slots[3])], {
    name: 'Round 01',
  });
  const finalRound = round(42, 3, [match(13, 42, slots[0], slots[2])], { name: 'Round 02' });
  const knockout = {
    ...bracket(3),
    inputs: slots,
    rounds: [sf, finalRound],
  } satisfies OpenApi.StageItemWithRounds;

  await tournamentApi(page, { stages: [stage(1, true, [knockout])] });

  // Mobile viewport uses the round-switcher tablist to avoid 2D panning.
  await page.setViewportSize({ height: 844, width: 390 });
  await page.goto('/tournaments/summer-cup/dashboard/bracket');
  const switcher = page.getByRole('tablist', { name: 'Select bracket round' });
  await expect(switcher).toBeVisible();
  await expect(switcher.getByRole('tab')).toHaveText(['SF', 'Final']);
  await expect(page.getByRole('link', { name: 'Bravo' })).toBeVisible();

  await switcher.getByRole('tab', { name: 'Final' }).click();
  await expect(page.getByRole('link', { name: 'Bravo' })).toBeHidden();
  await expect(page.getByRole('link', { name: 'Charlie' })).toBeVisible();

  // Desktop viewport shows all rounds and SVG connectors at once.
  await page.setViewportSize({ height: 800, width: 1280 });
  await expect(switcher).toBeHidden();
  await expect(page.locator('[data-bracket-viewer] svg path').first()).toBeVisible();
  await expect(page.getByRole('link', { name: 'Bravo' })).toBeVisible();
});

test('schedule quick-filters filter by completed, upcoming, and stage', async ({ page }) => {
  const finished = match(11, 41, slots[0], slots[1], {
    played: true,
    stage_item_input1_score: 2,
    stage_item_input2_score: 0,
  });
  const upcoming = match(12, 42, slots[2], slots[3], {
    start_time: '2030-06-01T11:00:00Z',
  });
  const groupA = {
    ...bracket(4),
    inputs: slots,
    name: 'Group A',
    rounds: [round(41, 4, [finished])],
    type: 'ROUND_ROBIN' as const,
    type_name: 'Round robin',
  };
  const groupB = {
    ...bracket(5),
    inputs: slots,
    name: 'Group B',
    rounds: [round(42, 5, [upcoming])],
    type: 'ROUND_ROBIN' as const,
    type_name: 'Round robin',
  };

  await tournamentApi(page, { stages: [stage(1, true, [groupA, groupB])] });
  await page.goto('/tournaments/summer-cup/dashboard/schedule');

  await page.getByRole('button', { name: /^Completed/ }).click();
  await expect(page.getByText('Alpha')).toBeVisible();
  await expect(page.getByText('Charlie')).toHaveCount(0);

  await page.getByRole('button', { name: 'Upcoming', exact: true }).click();
  await expect(page.getByText('Charlie')).toBeVisible();
  await expect(page.getByText('Alpha')).toHaveCount(0);

  await page.getByRole('button', { name: 'All', exact: true }).click();
  await page.getByLabel('All groups and brackets').selectOption('5');
  await expect(page.getByText('Charlie')).toBeVisible();
  await expect(page.getByText('Alpha')).toHaveCount(0);
});

test('big-screen header displays live clock, QR badge, and toggles auto-cycle mode', async ({
  page,
}) => {
  const group = {
    ...bracket(4),
    inputs: slots,
    name: 'Group A',
    rounds: [],
    type: 'ROUND_ROBIN' as const,
    type_name: 'Round robin',
  };
  await tournamentApi(page, { stages: [stage(1, true, [group, bracket(3)])] });
  await page.setViewportSize({ height: 1080, width: 1920 });
  await page.goto('/tournaments/summer-cup/dashboard/present/schedule');

  await expect(page.getByText('Updated just now')).toBeVisible();
  await expect(page.getByText('Scan on phone')).toBeVisible();

  await page.getByRole('button', { name: 'Auto-cycle' }).click();
  await expect(page).toHaveURL(/cycle=1/);
  await expect(page.getByRole('button', { name: 'Pause cycle' })).toBeVisible();
});

test('organizer uses CS2 map presets, inline SteamID edit, Swiss swap, slot auto-fill, and match history', async ({
  page,
}) => {
  await signIn(page.context());
  const emptyInputs = [
    { ...slots[0], id: 501, slot: 1, stage_item_id: 5, team_id: null },
    { ...slots[1], id: 502, slot: 2, stage_item_id: 5, team_id: null },
  ];
  const swissItem = {
    best_of: 3,
    created: '2030-06-01T09:00:00Z',
    id: 4,
    inputs: slots,
    name: 'Swiss Group',
    ranking_id: 1,
    rounds: [
      round(50, 4, [match(11, 50, slots[0], slots[1]), match(12, 50, slots[2], slots[3])], {
        is_draft: true,
        name: 'Round 01',
      }),
    ],
    scoring_mode: 'PER_GAME' as const,
    stage_id: 1,
    team_count: 4,
    type: 'SWISS' as const,
    type_name: 'Swiss',
  } satisfies OpenApi.StageItemWithRounds;
  const openGroup = {
    best_of: 3,
    created: '2030-06-01T09:00:00Z',
    id: 5,
    inputs: emptyInputs,
    name: 'Open Group',
    ranking_id: 1,
    rounds: [
      round(51, 5, [match(21, 51, slots[0], slots[1], { revision: 2 })], { name: 'Round 01' }),
    ],
    scoring_mode: 'PER_GAME' as const,
    stage_id: 1,
    team_count: 2,
    type: 'ROUND_ROBIN' as const,
    type_name: 'Round robin',
  } satisfies OpenApi.StageItemWithRounds;

  const preparation = {
    best_of: 3,
    current_run: null,
    digest: 'digest-1',
    map_pool: ['de_mirage', 'de_nuke'],
    match_id: 21,
    notices: [],
    problems: [],
    teams: [
      {
        label: 'Alpha',
        missing_steam_id_players: [{ name: 'Ann', player_id: 99 }],
        missing_steam_ids: ['Ann'],
        name: 'Alpha',
        players: [],
        reserves: [],
        slot: 1,
        team_id: 1,
      },
      {
        label: 'Bravo',
        missing_steam_id_players: [],
        missing_steam_ids: [],
        name: 'Bravo',
        players: [{ name: 'Ben', player_id: 2, steam_id64: '76561198000000002' }],
        reserves: [],
        slot: 2,
        team_id: 2,
      },
    ],
  } satisfies OpenApi.MatchZyPreparation;

  const { writes } = await tournamentApi(page, {
    availableInputs: {
      '1': [
        { already_taken: false, team_id: 1 },
        { already_taken: false, team_id: 2 },
      ],
    },
    matchzy: { enabled: true, runs: {} },
    preparations: { 21: preparation },
    stages: [stage(1, true, [swissItem, openGroup])],
    teams: [team(1, 'Alpha'), team(2, 'Bravo'), team(3, 'Charlie'), team(4, 'Delta')],
  });

  await page.route('**/api/tournaments/7/matches/21/changes', (route) =>
    route.fulfill({
      json: {
        data: [
          {
            after_map_name: 'de_nuke',
            after_score1: 13,
            after_score2: 7,
            before_map_name: null,
            before_score1: null,
            before_score2: null,
            change: 'RESULT_RECORDED',
            created: '2030-06-01T10:15:00Z',
            game_number: 1,
            id: 1,
            match_id: 21,
            reason: 'Confirmed by admin',
            user_name: 'Owner',
          },
        ],
      } satisfies OpenApi.MatchResultChangesResponse,
    }),
  );

  // 1. CS2 Active Duty preset button populates the 7 official maps in MatchZy settings.
  await page.goto('/tournaments/7/settings');
  await page.getByRole('button', { name: 'CS2 Active Duty (7)' }).click();
  await expect(page.getByLabel('Map pool')).toHaveValue(
    'de_ancient\nde_anubis\nde_dust2\nde_inferno\nde_mirage\nde_nuke\nde_train',
  );

  // 2. Stages page: MatchZy enabled defaults new stage items to PER_GAME scoring.
  await page.goto('/tournaments/7/stages');
  await expect(page.getByLabel('Scoring').last()).toHaveValue('PER_GAME');

  // 3. 2-click Swiss draft team swap.
  await page.getByRole('button', { name: 'Alpha', exact: true }).click();
  await page.getByRole('button', { name: 'Swap with Charlie' }).click();
  await expect
    .poll(() =>
      writes.some(
        (write) =>
          write.path === '/api/tournaments/7/rounds/50/swap' &&
          write.method === 'POST' &&
          (write.body as { match1_id?: number; match2_id?: number }).match1_id === 11 &&
          (write.body as { match1_id?: number; match2_id?: number }).match2_id === 12,
      ),
    )
    .toBe(true);

  // 4. Inline SteamID edit inside Game server panel on published match 21.
  await page.locator('summary').filter({ hasText: 'Game server' }).first().click();
  await page.getByLabel('Ann SteamID').fill('76561198000000099');
  await page.getByRole('button', { name: 'Save SteamID' }).click();
  await expect
    .poll(() => writes.some((write) => write.path === '/api/players/99' && write.method === 'PUT'))
    .toBe(true);

  // 5. Match Timing override and History viewer on published match 21.
  await page.getByRole('button', { name: 'Custom timing' }).first().click();
  await page.getByLabel('Match duration (min)').fill('55');
  await page
    .getByLabel('Match duration (min)')
    .locator('..')
    .locator('..')
    .getByRole('button', { name: 'Save' })
    .click();
  await expect
    .poll(() =>
      writes.some(
        (write) =>
          write.path === '/api/tournaments/7/matches/21' &&
          (write.body as { custom_duration_minutes?: number }).custom_duration_minutes === 55,
      ),
    )
    .toBe(true);

  await page.getByRole('button', { name: 'History' }).first().click();
  await expect(page.getByText('Confirmed by admin')).toBeVisible();

  // 6. 1-click Auto-fill in order on Open Group slots.
  await page.getByRole('button', { name: 'Auto-fill in order' }).click();
  await expect
    .poll(
      () =>
        writes.filter(
          (write) =>
            write.method === 'PUT' && write.path.startsWith('/api/tournaments/7/stage_items/5/'),
        ).length,
    )
    .toBe(2);
});
