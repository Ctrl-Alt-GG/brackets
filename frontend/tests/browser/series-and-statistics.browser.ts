import { expect, test } from '@playwright/test';

import type * as OpenApi from '../../src/openapi';
import {
  bracket,
  game,
  inputs,
  match,
  round,
  sharedPlayer,
  signIn,
  stage,
  tournamentApi,
  type Write,
} from './fixtures';

const slots = inputs(4, [1, 2]);

/** A group of Alpha and Bravo, who play a best of three scored per game. */
function seriesGroup(matches: OpenApi.MatchWithDetails[]) {
  return {
    ...bracket(4),
    best_of: 3,
    inputs: slots,
    name: 'Group A',
    rounds: [round(41, 4, matches, { name: 'Round 01' })],
    scoring_mode: 'PER_GAME',
    team_count: 2,
    type: 'ROUND_ROBIN',
    type_name: 'Round robin',
  } satisfies OpenApi.StageItemWithRounds;
}

function resultWrites(writes: Write[]) {
  return writes.filter((write) => write.path.startsWith('/api/tournaments/7/matches/'));
}

/** A player's statistics of a game: without a name for one the config didn't list. */
function scoreboardPlayer(name: string | null, kills: number) {
  return {
    adr: name ? 93.7 : null,
    assists: 4,
    damage: 1874,
    deaths: 9,
    enemies_flashed: 6,
    enemy2ks: 3,
    enemy3ks: 1,
    enemy4ks: 1,
    enemy5ks: 0,
    entry_wins: 4,
    headshot_percentage: 44.4,
    kills,
    name,
    player_id: name ? kills : null,
    utility_damage: 96,
    v1_wins: 1,
    v2_wins: 0,
  } satisfies OpenApi.ScoreboardPlayer;
}

/** A player's totals over the tournament's maps with statistics. */
function leaderboardPlayer(
  id: number,
  name: string,
  overrides: Partial<OpenApi.LeaderboardPlayer> = {},
) {
  return {
    adr: 80,
    assists: 4,
    clutch_wins: 1,
    damage: 1600,
    deaths: 10,
    enemy4ks: 0,
    enemy5ks: 0,
    entry_wins: 2,
    games: 1,
    headshot_percentage: 50,
    kd: 1,
    kills: 10,
    name,
    player_id: id,
    rounds: 20,
    team_id: null,
    team_name: null,
    ...overrides,
  } satisfies OpenApi.LeaderboardPlayer;
}

/** A team of the group with one win, and the rounds of its games. */
function standing(id: number, roundsFor: number, roundsAgainst: number) {
  return {
    draws: 0,
    game_score_against: roundsAgainst,
    game_score_for: roundsFor,
    games_played: 2,
    losses: 0,
    points: '1',
    score_against: 1,
    score_for: 1,
    stage_item_input_id: id,
    wins: 1,
  } satisfies OpenApi.StageItemInputStanding;
}

const impact = {
  digest: 'digest-of-what-it-takes-back',
  dropped_statistics: 1,
  matches: [],
  qualifiers: [],
  retired_run_id: null,
  voided_games: [
    { game_number: 3, has_stats: true, map_name: 'de_inferno', score1: 13, score2: 5 },
  ],
} satisfies OpenApi.CorrectionImpact;

test('an organizer enters a series game by game, and reviews what a correction takes back', async ({
  page,
}) => {
  await signIn(page.context());
  const games = [game(1, 13, 7), game(2, 7, 13), game(3, 13, 5, { map_name: 'de_inferno' })];
  const decided = match(11, 41, slots[0], slots[1], {
    games,
    played: true,
    revision: 4,
    stage_item_input1_score: 2,
    stage_item_input2_score: 1,
  });
  const underway = match(12, 41, slots[0], slots[1], { games: [game(1, 13, 7)], revision: 1 });
  let reviewed = false;
  const { writes } = await tournamentApi(
    page,
    { stages: [stage(1, true, [seriesGroup([decided, underway])])] },
    (write) => {
      if (write.path.endsWith('/matches/11/games/2') && !reviewed) {
        reviewed = true;
        return {
          json: {
            detail: {
              code: 'impact_not_acknowledged',
              impact,
              message: 'This change takes back more than this result.',
              revision: 4,
            },
          },
          status: 409,
        };
      }
      return undefined;
    },
  );
  await page.goto('/tournaments/7/stages');

  await expect(page.getByText('Best of 3, decided 2–1')).toBeVisible();
  await expect(page.getByText('Best of 3, 1–0 so far')).toBeVisible();
  const nextGame = page.locator('form').filter({ hasText: 'Game 2' }).last();
  await nextGame.getByLabel('Alpha score').fill('13');
  await nextGame.getByLabel('Bravo score').fill('11');
  await nextGame.getByLabel('Map').fill('de_mirage');
  await nextGame.getByRole('button', { name: 'Save game' }).click();

  const correction = page.locator('form').filter({ hasText: 'Game 2' }).first();
  await correction.getByLabel('Alpha score').fill('13');
  await correction.getByLabel('Bravo score').fill('7');
  await correction.getByRole('button', { name: 'Save game' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText(
    'Game 3 (de_inferno 13–5) stops counting, with its statistics.',
  );
  await expect(dialog).toContainText(
    'The statistics received for 1 game without a confirmed score are discarded.',
  );
  await dialog.getByRole('button', { name: 'Save anyway' }).click();

  await expect
    .poll(() => resultWrites(writes))
    .toEqual([
      {
        body: { expected_revision: 1, map_name: 'de_mirage', score1: 13, score2: 11 },
        method: 'PUT',
        path: '/api/tournaments/7/matches/12/games/2',
      },
      {
        body: { expected_revision: 4, map_name: null, score1: 13, score2: 7 },
        method: 'PUT',
        path: '/api/tournaments/7/matches/11/games/2',
      },
      {
        body: {
          acknowledged_impact: impact.digest,
          expected_revision: 4,
          map_name: null,
          score1: 13,
          score2: 7,
        },
        method: 'PUT',
        path: '/api/tournaments/7/matches/11/games/2',
      },
    ]);
});

test('declining to take back what a correction would is not an error', async ({ page }) => {
  await signIn(page.context());
  const decided = match(11, 41, slots[0], slots[1], {
    games: [game(1, 13, 7), game(2, 7, 13), game(3, 13, 5)],
    played: true,
    revision: 4,
    stage_item_input1_score: 2,
    stage_item_input2_score: 1,
  });
  const { writes } = await tournamentApi(
    page,
    { stages: [stage(1, true, [seriesGroup([decided])])] },
    () => ({
      json: {
        detail: { code: 'impact_not_acknowledged', impact, message: 'Review it.', revision: 4 },
      },
      status: 409,
    }),
  );
  await page.goto('/tournaments/7/stages');
  // Every match of the round has a result, so the round starts folded.
  await page.locator('summary').filter({ hasText: 'Round 01' }).click();

  const correction = page.locator('form').filter({ hasText: 'Game 2' });
  await correction.getByLabel('Alpha score').fill('13');
  await correction.getByLabel('Bravo score').fill('7');
  await correction.getByRole('button', { name: 'Save game' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Cancel' }).click();

  await expect.poll(() => resultWrites(writes).length).toBe(1);
  await expect(page.getByText('Review it.')).toHaveCount(0);
  await expect(correction.getByLabel('Bravo score')).toHaveValue('7');
});

test('visitors follow a series by its games and open the players’ statistics', async ({ page }) => {
  const finished = match(11, 41, slots[0], slots[1], {
    games: [
      game(1, 13, 7, { has_stats: true, map_name: 'de_nuke' }),
      game(2, 13, 10, { map_name: 'de_mirage' }),
    ],
    played: true,
    stage_item_input1_score: 2,
    stage_item_input2_score: 0,
  });
  const underway = match(12, 41, slots[1], slots[0], {
    games: [game(1, 13, 9, { map_name: 'de_ancient' })],
  });
  await tournamentApi(page, {
    leaderboard: {
      players: [
        leaderboardPlayer(1, 'Ann', {
          adr: 93.7,
          deaths: 0,
          kd: null,
          kills: 18,
          team_id: 1,
          team_name: 'Alpha',
        }),
      ],
    },
    scoreboards: {
      11: {
        games: [
          {
            game_number: 1,
            has_stats: true,
            map_name: 'de_nuke',
            score1: 13,
            score2: 7,
            sides: [
              { players: [scoreboardPlayer('Ann', 18)], slot: 1 },
              { players: [scoreboardPlayer('Ben', 12)], slot: 2 },
              { players: [scoreboardPlayer(null, 1)], slot: null },
            ],
          },
          {
            game_number: 2,
            has_stats: false,
            map_name: 'de_mirage',
            score1: 13,
            score2: 10,
            sides: [
              { players: [], slot: 1 },
              { players: [], slot: 2 },
            ],
          },
        ],
        match_id: 11,
      },
    },
    stages: [stage(1, true, [seriesGroup([finished, underway])])],
  });
  await page.goto('/tournaments/summer-cup/dashboard/schedule');

  await expect(page.getByText('Games won so far')).toBeVisible();
  await expect(page.getByText('de_ancient 13–9')).toBeVisible();
  await page.locator('summary').filter({ hasText: 'Finished matches (1)' }).click();
  await expect(page.getByText('de_nuke 13–7 · de_mirage 13–10')).toBeVisible();
  await page.getByRole('button', { name: 'Scoreboard' }).click();
  const scoreboard = page.getByRole('dialog', { name: 'Scoreboard: Alpha vs Bravo' });
  await expect(scoreboard.getByRole('row', { name: /Ann/ })).toContainText('93.7');
  await expect(scoreboard.getByText('Unmatched player')).toBeVisible();
  await expect(scoreboard.getByText('No player statistics for this game.')).toBeVisible();
  await scoreboard.getByRole('button', { name: 'Close' }).click();

  await page.getByRole('link', { name: 'Stats' }).click();
  const row = page.getByRole('row', { name: /Ann/ });
  await expect(row).toContainText('Alpha');
  // Kills per death has no value without deaths.
  await expect(row.getByRole('cell').nth(6)).toHaveText('—');
});

test('the leaderboard sorts by a column, with averages that have no value last', async ({
  page,
}) => {
  await tournamentApi(page, {
    leaderboard: {
      players: [
        leaderboardPlayer(1, 'Bob', { adr: 70, kd: null }),
        leaderboardPlayer(2, 'anna', { adr: 90, kd: 2 }),
        leaderboardPlayer(3, 'Cid', { adr: null, kd: 0.5 }),
        leaderboardPlayer(4, 'Dee', { adr: 90, kd: 2 }),
      ],
    },
    stages: [stage(1, true, [seriesGroup([])])],
  });
  await page.goto('/tournaments/summer-cup/dashboard/stats');
  const leaderboard = page.getByRole('table');
  const names = leaderboard.getByRole('row').locator('td:first-child');

  // Best average damage first. Equal values keep the order of names, whatever their case.
  await expect(names).toHaveText(['anna', 'Dee', 'Bob', 'Cid']);
  await leaderboard.getByRole('button', { name: 'K/D' }).click();
  await expect(names).toHaveText(['anna', 'Dee', 'Cid', 'Bob']);
  await leaderboard.getByRole('button', { name: /^K\/D/ }).click();
  await expect(names).toHaveText(['Cid', 'anna', 'Dee', 'Bob']);
  await leaderboard.getByRole('button', { name: 'Player' }).click();
  await expect(names).toHaveText(['anna', 'Bob', 'Cid', 'Dee']);
  await expect(leaderboard.getByRole('columnheader', { name: /^Player/ })).toHaveAttribute(
    'aria-sort',
    'ascending',
  );
});

test('standings show the rounds of a group’s games, also when they even out', async ({ page }) => {
  await tournamentApi(page, {
    stages: [stage(1, true, [seriesGroup([])])],
    standings: { '4': [standing(slots[0].id, 26, 17), standing(slots[1].id, 17, 17)] },
  });
  await page.goto('/tournaments/summer-cup/dashboard/standings');

  await expect(page.getByRole('columnheader', { name: 'Rounds' })).toBeVisible();
  await expect(page.getByRole('row', { name: /Alpha/ })).toContainText('+9');
  await expect(page.getByRole('row', { name: /Bravo/ }).getByRole('cell').nth(7)).toHaveText('0');
});

test('MatchZy is set up in the settings, and a match prepared for its server', async ({ page }) => {
  await signIn(page.context());
  const underway = match(12, 41, slots[0], slots[1], { revision: 1 });
  const preparation = {
    best_of: 3,
    current_run: null,
    digest: 'digest-of-the-config',
    map_pool: ['de_nuke', 'de_mirage', 'de_inferno'],
    match_id: 12,
    notices: [],
    problems: [],
    teams: [1, 2].map((slot) => ({
      label: slot === 1 ? 'Alpha' : 'Bravo',
      missing_steam_ids: slot === 1 ? ['Ann'] : [],
      name: slot === 1 ? 'Alpha' : 'Bravo',
      players: [{ name: `Player ${slot}`, player_id: slot, steam_id64: `7656119800000000${slot}` }],
      reserves: [],
      slot,
      team_id: slot,
    })),
  } satisfies OpenApi.MatchZyPreparation;
  const { writes } = await tournamentApi(page, {
    matchzy: { enabled: true, runs: {} },
    preparations: { 12: preparation },
    stages: [stage(1, true, [seriesGroup([underway])])],
  });

  await page.goto('/tournaments/7/settings');
  await page.getByLabel('Map pool').fill('de_nuke\nde_mirage\n de_inferno ');
  await page.getByRole('spinbutton', { name: 'Players per team' }).fill('2');
  await page.getByText('Wingman (at most two players per team)').click();
  await page.getByRole('button', { name: 'Save and turn on' }).click();
  await expect(page.getByText('MatchZy settings saved.')).toBeVisible();

  await page.goto('/tournaments/7/stages');
  await page.locator('summary').filter({ hasText: 'Game server' }).click();
  await expect(page.getByText('Without a SteamID: Ann')).toBeVisible();
  await page.getByRole('button', { name: 'Prepare match' }).click();

  await expect
    .poll(() => writes)
    .toEqual([
      {
        body: {
          map_pool: ['de_nuke', 'de_mirage', 'de_inferno'],
          players_per_team: 2,
          side_type: 'standard',
          veto_first: 'team1',
          wingman: true,
        },
        method: 'PUT',
        path: '/api/tournaments/7/matchzy',
      },
      {
        body: { expected_digest: 'digest-of-the-config', replace: false },
        method: 'POST',
        path: '/api/tournaments/7/matches/12/matchzy/runs',
      },
    ]);
});

test('statistics a game server sent wait for their game, to be replaced or removed', async ({
  page,
}) => {
  await signIn(page.context());
  const underway = match(12, 41, slots[0], slots[1], {
    games: [game(1, 13, 7, { has_stats: true })],
    revision: 3,
  });
  const { writes } = await tournamentApi(page, {
    matchzy: { enabled: true, runs: { 12: { games_with_stats: [1, 2], run_id: 5 } } },
    stages: [stage(1, true, [seriesGroup([underway])])],
  });
  await page.goto('/tournaments/7/stages');

  await expect(page.getByText('Awaiting score')).toBeVisible();
  const nextGame = page.locator('form').filter({ hasText: 'Game 2' });
  await expect(nextGame.getByText('Statistics', { exact: true })).toBeVisible();
  await nextGame.getByLabel('Alpha score').fill('13');
  await nextGame.getByLabel('Bravo score').fill('9');
  await nextGame.getByRole('button', { name: 'Save game' }).click();

  const confirmed = page.locator('form').filter({ hasText: 'Game 1' });
  await confirmed.getByLabel('Replace its statistics with a file (CSV)').setInputFiles({
    buffer: Buffer.from('matchid,mapnumber\n5,0\n'),
    mimeType: 'text/csv',
    name: 'match_data_map0_5.csv',
  });
  await confirmed.getByRole('button', { name: 'Save game' }).click();
  // The game has statistics already: the file replaces them once the organizer agrees.
  await page.getByRole('dialog').getByRole('button', { name: 'Replace statistics' }).click();

  await nextGame.getByRole('button', { name: 'Remove statistics' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Remove statistics' }).click();

  await expect
    .poll(() => resultWrites(writes).map((write) => `${write.method} ${write.path}`))
    .toEqual([
      'PUT /api/tournaments/7/matches/12/games/2',
      'POST /api/tournaments/7/matches/12/games/1/matchzy/confirm',
      'DELETE /api/tournaments/7/matches/12/games/2/stats',
    ]);
  const [saved, replaced] = resultWrites(writes);
  // The next game is confirmed with its score alone: its statistics are on the server already.
  expect(saved.body).toEqual({ expected_revision: 3, map_name: null, score1: 13, score2: 9 });
  const form = (replaced.body as { multipart: string }).multipart;
  expect(form).toContain('filename="match_data_map0_5.csv"');
  expect(form).toMatch(/name="replace"\r\n\r\ntrue\r\n/);
});

test('a SteamID the organizer doesn’t see stays when the player is renamed', async ({ page }) => {
  await signIn(page.context());
  const { writes } = await tournamentApi(page, {
    pool: {
      players: [
        sharedPlayer(1, 'Gabe', '76561197960287930', { shown: false }),
        sharedPlayer(2, 'Robin', '76561197960287931'),
      ],
      teams: [],
    },
  });
  await page.goto('/roster');

  await expect(page.getByText('In no team yet · 76561197960287931')).toBeVisible();
  const gabe = page
    .locator('details')
    .filter({ has: page.locator('summary', { hasText: 'Gabe' }) });
  await gabe.locator('summary').click();
  await expect(gabe.getByRole('textbox', { name: 'SteamID' })).toHaveAttribute(
    'placeholder',
    'Saved. Enter another one to replace it.',
  );
  await gabe.getByRole('textbox', { name: 'Name' }).fill('Gabe N');
  await gabe.getByRole('button', { name: 'Save' }).click();

  await expect
    .poll(() => writes)
    .toEqual([{ body: { name: 'Gabe N' }, method: 'PUT', path: '/api/players/1' }]);
});

test('a player is saved with their SteamID', async ({ page }) => {
  await signIn(page.context());
  const { writes } = await tournamentApi(page, { pool: { players: [], teams: [] } });
  await page.goto('/roster');

  await page.getByLabel('Player name').fill('Gabe');
  await page.getByRole('textbox', { name: 'SteamID' }).fill('STEAM_0:0:11101');
  await page.getByRole('button', { name: 'Add player' }).click();

  await expect
    .poll(() => writes)
    .toEqual([
      {
        body: { name: 'Gabe', steam_id64: 'STEAM_0:0:11101' },
        method: 'POST',
        path: '/api/players',
      },
    ]);
});
