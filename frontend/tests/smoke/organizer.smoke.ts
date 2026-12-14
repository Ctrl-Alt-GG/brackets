import { expect, test, type Page } from '@playwright/test';

import type * as OpenApi from '../../src/openapi';
import { ORGANIZER } from './organizer';

/** The API as the signed-in organizer, with the session cookie that logging in set. */
async function call<T>(page: Page, method: 'GET' | 'POST' | 'PUT', path: string, data?: unknown) {
  const response = await page.request.fetch(`/api${path}`, {
    data,
    // Changes signed in with the cookie need this header (CSRF protection).
    headers: { 'X-Requested-With': 'XMLHttpRequest' },
    method,
  });
  expect(response.ok(), `${method} ${path}: ${await response.text()}`).toBe(true);
  return (await response.json()) as T;
}

async function workspace(page: Page, tournamentId: number) {
  const response = await call<OpenApi.TournamentWorkspaceResponse>(
    page,
    'GET',
    `/tournaments/${tournamentId}/workspace`,
  );
  return response.data;
}

/** A tournament of two teams in a round robin, which is being played. */
async function seedTournament(page: Page) {
  const { data: tournament } = await call<OpenApi.TournamentResponse>(
    page,
    'POST',
    '/tournaments',
    {
      dashboard_public: true,
      duration_minutes: 20,
      margin_minutes: 5,
      name: 'Smoke Cup',
      start_time: new Date().toISOString(),
    } satisfies OpenApi.TournamentBody,
  );
  const path = `/tournaments/${tournament.id}`;
  // Teams are shared by every tournament: they are created first, and then take part.
  const teams = await Promise.all(
    ['Red', 'Blue'].map(async (name) => {
      const team = await call<OpenApi.SingleTeamResponse>(page, 'POST', '/teams', {
        name,
      } satisfies OpenApi.TeamBody);
      return team.data;
    }),
  );
  await call(page, 'POST', `${path}/teams`, {
    team_ids: teams.map((team) => team.id),
  } satisfies OpenApi.TournamentTeamsBody);

  await call(page, 'POST', `${path}/stages`);
  const { rankings, stages } = await workspace(page, tournament.id);
  await call(page, 'POST', `${path}/stage_items`, {
    name: 'Group',
    ranking_id: rankings[0].id,
    stage_id: stages[0].id,
    team_count: 2,
    type: 'ROUND_ROBIN',
  } satisfies OpenApi.StageItemCreateBody);
  const [stageItem] = (await workspace(page, tournament.id)).stages[0].stage_items;
  await Promise.all(
    stageItem.inputs.map((input, index) =>
      call(page, 'PUT', `${path}/stage_items/${stageItem.id}/inputs/${input.id}`, {
        team_id: teams[index].id,
      } satisfies OpenApi.StageItemInputUpdateBodyFinal),
    ),
  );
  await call(page, 'POST', `${path}/stages/activate`, {
    direction: 'next',
  } satisfies OpenApi.StageActivateBody);
  return tournament.id;
}

async function logIn(page: Page) {
  await page.goto('/login');
  await page.getByLabel('Email').fill(ORGANIZER.email);
  await page.getByLabel('Password').fill(ORGANIZER.password);
  await page.getByRole('button', { name: 'Log in' }).click();
  await expect(page.getByText('Logged in successfully.')).toBeVisible();
}

// The 36 columns of MatchZy 0.9.3's statistics files.
const STATS_COLUMNS = [
  'matchid',
  'mapnumber',
  'steamid64',
  'team',
  'name',
  'kills',
  'deaths',
  'damage',
  'assists',
  'enemy5ks',
  'enemy4ks',
  'enemy3ks',
  'enemy2ks',
  'utility_count',
  'utility_damage',
  'utility_successes',
  'utility_enemies',
  'flash_count',
  'flash_successes',
  'health_points_removed_total',
  'health_points_dealt_total',
  'shots_fired_total',
  'shots_on_target_total',
  'v1_count',
  'v1_wins',
  'v2_count',
  'v2_wins',
  'entry_count',
  'entry_wins',
  'equipment_value',
  'money_saved',
  'kill_reward',
  'live_time',
  'head_shot_kills',
  'cash_earned',
  'enemies_flashed',
];

/** A MatchZy statistics file of one map (counted from 0), with a row per player. */
function statsFile(
  runId: number,
  mapNumber: number,
  players: Array<{ steamId: string; team: string; name: string }>,
) {
  const rows = players.map(({ name, steamId, team }, index) =>
    [runId, mapNumber, steamId, team, name, 10 + index, 5, 1500 + index, ...Array(28).fill(index)]
      .map(String)
      .join(','),
  );
  return [STATS_COLUMNS.join(','), ...rows].join('\n');
}

test('an organizer logs in, edits a ranking, enters a score and logs out', async ({ page }) => {
  await logIn(page);
  const cookies = await page.context().cookies();
  expect(cookies.find((cookie) => cookie.name === 'bracket_session')?.httpOnly).toBe(true);

  const tournamentId = await seedTournament(page);

  // The API keeps points as decimals, and sends them back in its own notation.
  await page.goto(`/tournaments/${tournamentId}/rankings`);
  const ranking = page.locator('details').filter({ hasText: 'Points rule 1' });
  await ranking.locator('summary').click();
  await ranking.getByLabel('Win points').fill('3');
  await ranking.getByRole('button', { name: 'Save rule' }).click();
  await expect(page.getByText('Points rule saved.')).toBeVisible();
  await expect(ranking.locator('summary')).toContainText('Win 3 · Draw 0.5 · Loss 0');
  await page.reload();
  await ranking.locator('summary').click();
  await expect(ranking.getByLabel('Win points')).toHaveValue('3');
  await expect(ranking.getByLabel('Draw points')).toHaveValue('0.5');

  // The refresh after the score is saved shows the match as played.
  await page.goto(`/tournaments/${tournamentId}/schedule`);
  await expect(page.getByText('0 of 1 matches played')).toBeVisible();
  await page.getByLabel('Red score').fill('2');
  await page.getByLabel('Blue score').fill('1');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.getByText('Score saved: Red vs Blue.')).toBeVisible();
  await expect(page.getByText('1 of 1 matches played')).toBeVisible();

  await page.getByRole('button', { name: 'Log out' }).click();
  await expect(page.getByText('Logged out successfully.')).toBeVisible();
  expect((await page.context().cookies()).some((cookie) => cookie.name === 'bracket_session')).toBe(
    false,
  );
  expect((await page.request.get('/api/users/me')).status()).toBe(401);
});

test('an organizer prepares a series for MatchZy and confirms its games with statistics', async ({
  page,
  request,
}) => {
  await logIn(page);
  // Unique per run, as a SteamID belongs to one player of the shared directory.
  const steamIds = [1, 2].map((offset) =>
    String(76561198000000000n + BigInt(Date.now() % 1_000_000_000) * 2n + BigInt(offset)),
  );
  const { data: tournament } = await call<OpenApi.TournamentResponse>(
    page,
    'POST',
    '/tournaments',
    {
      dashboard_public: true,
      duration_minutes: 20,
      margin_minutes: 5,
      name: 'MatchZy Cup',
      start_time: new Date().toISOString(),
    } satisfies OpenApi.TournamentBody,
  );
  const path = `/tournaments/${tournament.id}`;
  const teams = await Promise.all(
    [
      ['Red', 'Rae'],
      ['Blue', 'Bo'],
    ].map(async ([name, playerName], index) => {
      const player = await call<OpenApi.SinglePlayerResponse>(page, 'POST', '/players', {
        name: playerName,
        steam_id64: steamIds[index],
      } satisfies OpenApi.PlayerBody);
      const team = await call<OpenApi.SingleTeamResponse>(page, 'POST', '/teams', {
        members: [{ active: true, player_id: player.data.id }],
        name,
      } satisfies OpenApi.TeamBody);
      return team.data;
    }),
  );
  await call(page, 'POST', `${path}/teams`, {
    team_ids: teams.map((team) => team.id),
  } satisfies OpenApi.TournamentTeamsBody);
  await call(page, 'POST', `${path}/stages`);
  const { rankings, stages } = await workspace(page, tournament.id);
  await call(page, 'POST', `${path}/stage_items`, {
    best_of: 3,
    name: 'Group',
    ranking_id: rankings[0].id,
    scoring_mode: 'PER_GAME',
    stage_id: stages[0].id,
    team_count: 2,
    type: 'ROUND_ROBIN',
  } satisfies OpenApi.StageItemCreateBody);
  const [stageItem] = (await workspace(page, tournament.id)).stages[0].stage_items;
  await Promise.all(
    stageItem.inputs.map((input, index) =>
      call(page, 'PUT', `${path}/stage_items/${stageItem.id}/inputs/${input.id}`, {
        team_id: teams[index].id,
      } satisfies OpenApi.StageItemInputUpdateBodyFinal),
    ),
  );
  await call(page, 'POST', `${path}/stages/activate`, {
    direction: 'next',
  } satisfies OpenApi.StageActivateBody);

  await page.goto(`/tournaments/${tournament.id}/settings`);
  await page.getByLabel('Map pool').fill('de_nuke\nde_mirage\nde_inferno');
  await page.getByRole('spinbutton', { name: 'Players per team' }).fill('1');
  await page.getByRole('button', { name: 'Save and turn on' }).click();
  await expect(page.getByText('MatchZy settings saved.')).toBeVisible();

  await page.goto(`/tournaments/${tournament.id}/schedule`);
  await page.locator('summary').filter({ hasText: 'Game server' }).click();
  await page.getByRole('button', { name: 'Prepare match' }).click();
  await expect(page.getByText(/Config issued: match ID \d+\./)).toBeVisible();
  const { matchzy, stages: played } = await workspace(page, tournament.id);
  const [match] = played[0].stage_items[0].rounds[0].matches;
  const runId = matchzy.runs[String(match.id)].run_id;
  const [first, second] = [match.stage_item_input1, match.stage_item_input2].map((input) =>
    teams.findIndex((team) => team.id === input?.team_id),
  );
  const players = [
    { name: 'Rae', steamId: steamIds[0], team: 'Red' },
    { name: 'Bo', steamId: steamIds[1], team: 'Blue' },
  ];

  // The organizer sends the first game's file with its score.
  const game1 = page.locator('form').filter({ hasText: 'Game 1' });
  await game1.getByLabel(`${teams[first].name} score`).fill('13');
  await game1.getByLabel(`${teams[second].name} score`).fill('7');
  await game1.getByLabel('Map').fill('de_nuke');
  await game1.getByLabel('MatchZy statistics file (CSV)').setInputFiles({
    buffer: Buffer.from(statsFile(runId, 0, players)),
    mimeType: 'text/csv',
    name: `match_data_map0_${runId}.csv`,
  });
  await game1.getByRole('button', { name: 'Save game' }).click();
  await expect(page.getByText('Game 1 saved.')).toBeVisible();
  await expect(page.getByText('Best of 3, 1–0 so far')).toBeVisible();

  // The server sends the second game's file itself, before its score is in. It has no session.
  const { data: serverKey } = await call<OpenApi.MatchZyServerKeyResponse>(
    page,
    'GET',
    `${path}/matchzy/server_key`,
  );
  const sent = await request.post(`/api${path}/matchzy/stats`, {
    headers: { [serverKey.header]: serverKey.key },
    multipart: {
      file: {
        buffer: Buffer.from(statsFile(runId, 1, players)),
        mimeType: 'text/csv',
        name: `match_data_map1_${runId}.csv`,
      },
    },
  });
  expect(sent.status(), await sent.text()).toBe(200);
  await page.reload();
  await expect(page.getByText('Awaiting score')).toBeVisible();

  const game2 = page.locator('form').filter({ hasText: 'Game 2' });
  await game2.getByLabel(`${teams[first].name} score`).fill('13');
  await game2.getByLabel(`${teams[second].name} score`).fill('9');
  await game2.getByRole('button', { name: 'Save game' }).click();
  await expect(page.getByText('Best of 3, decided 2–0')).toBeVisible();

  // Visitors see the series, its statistics and the players' totals.
  // With every match finished, the finished matches are shown unfolded.
  await page.goto(`/tournaments/${tournament.id}/dashboard/schedule`);
  await expect(page.getByText('de_nuke 13–7 · Game 2 13–9')).toBeVisible();
  await page.getByRole('button', { name: 'Scoreboard' }).click();
  // Both games have statistics: the organizer's file and the server's.
  const scoreboard = page.getByRole('dialog');
  await expect(scoreboard.getByRole('row', { name: /Rae/ })).toHaveCount(2);
  await expect(scoreboard.getByRole('row', { name: /Bo/ })).toHaveCount(2);
  await scoreboard.getByRole('button', { name: 'Close' }).click();
  await page.getByRole('link', { name: 'Stats' }).click();
  await expect(page.getByRole('row', { name: /Rae/ })).toContainText('Red');
  await expect(page.getByText(steamIds[0])).toHaveCount(0);
});

test('two organizer sessions review an entire score before replacing it', async ({
  browser,
  page,
}) => {
  await logIn(page);
  const id = await seedTournament(page);
  const path = `/tournaments/${id}/schedule`;
  const other = await browser.newPage({ baseURL: new URL(page.url()).origin });
  try {
    await logIn(other);
    await other.goto(path);
    const save = other.getByRole('button', { name: 'Save', exact: true });
    await other.getByLabel('Red score').fill('2');
    await other.getByLabel('Blue score').fill('1');
    await save.click();
    await expect(other.getByText('1 of 1 matches played')).toBeVisible();

    await page.goto(path);
    const red = page.getByLabel('Red score');
    const blue = page.getByLabel('Blue score');
    await expect(red).toHaveValue('2');
    await red.fill('3');
    await other.getByLabel('Red score').fill('4');
    await other.getByLabel('Blue score').fill('2');
    const saved = other.waitForResponse((response) => response.request().method() === 'PUT');
    await save.click();
    expect((await saved).ok()).toBe(true);
    await page.getByRole('button', { name: 'Save', exact: true }).click();
    await expect(page.getByText('Saved score: 4–2')).toBeVisible();
    await expect(red).toHaveValue('3');
    await expect(blue).toHaveValue('1');
    await page.getByRole('button', { name: 'Keep my score' }).click();
    const reviewed = page.waitForRequest((request) => request.method() === 'PUT');
    await page.getByRole('button', { name: 'Save', exact: true }).click();
    expect((await reviewed).postDataJSON()).toEqual({
      expected_revision: 2,
      score_only: true,
      scoreless_result: false,
      stage_item_input1_score: 3,
      stage_item_input2_score: 1,
    });
    await expect(page.getByText('Score saved: Red vs Blue.')).toBeVisible();
    await other.reload();
    await expect(other.getByLabel('Red score')).toHaveValue('3');
    await expect(other.getByLabel('Blue score')).toHaveValue('1');
  } finally {
    await other.close();
  }
});
