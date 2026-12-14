import { expect, test } from '@playwright/test';

import { bracket, refresh, signIn, stage, team, tournamentApi } from './fixtures';

test('legacy links open the corresponding schedules in Hungarian', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('bracket:language', 'hu'));
  await signIn(page.context());
  await tournamentApi(page);
  await page.goto('/tournaments/7/results');
  await expect(page).toHaveURL(/\/7\/schedule$/);
  await expect(page).toHaveTitle(/^Menetrend · Summer Cup/);
  await expect(page.locator('.tab-active')).toHaveText('Menetrend');
  await page.goto('/tournaments/7/dashboard/present/courts');
  await expect(page).toHaveURL(/\/7\/dashboard\/present\/schedule$/);
  await expect(page.getByRole('navigation')).toHaveCount(0);
});

test('team details use the team name, keep Teams active and switch back to the roster', async ({
  page,
}) => {
  await signIn(page.context());
  await tournamentApi(page, { teams: [team(12, 'North')] });
  await page.goto('/tournaments/7/dashboard/teams/12');
  await expect(page).toHaveTitle(/^North · Summer Cup/);
  await expect(page.locator('.tab-active')).toHaveText('Teams');
  await expect(page.getByRole('link', { name: 'Organizer view' })).toHaveAttribute(
    'href',
    '/tournaments/7/teams',
  );
});

test('a signed-in visitor follows the public counterpart or gets the read-only notice', async ({
  page,
}) => {
  await signIn(page.context());
  await tournamentApi(page, { canManage: false, stages: [stage(1, true, [bracket()])] });
  await page.goto('/tournaments/7/stages');
  await expect(page).toHaveURL(/\/dashboard\/bracket$/);
  await expect(page.locator('.tab-active')).toHaveText('Bracket');
  await expect(page.getByRole('link', { name: 'Organizer view' })).toHaveCount(0);
  await page.goto('/tournaments/7/settings');
  await expect(page.getByText('Read-only access')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Open the Details page' })).toHaveAttribute(
    'href',
    '/tournaments/summer-cup/dashboard',
  );
});

test('a removed public link stops displaying the previous event', async ({ page }) => {
  const { state } = await tournamentApi(page);
  await page.goto('/tournaments/summer-cup/dashboard');
  await expect(page.getByRole('heading', { name: 'Summer Cup', exact: true })).toBeVisible();
  await page.route('**/by-link/summer-cup/details', (route) =>
    route.fulfill({ status: 404, json: { detail: 'Link removed' } }),
  );
  await refresh(page);
  await expect(page.getByText('Link removed')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Summer Cup', exact: true })).toHaveCount(0);
  await page.unroute('**/by-link/summer-cup/details');
  state.tournament = { ...state.tournament, id: 8, name: 'Winter Cup' };
  await refresh(page);
  await expect(page.getByRole('heading', { name: 'Winter Cup', exact: true })).toBeVisible();
});

test('a signed-in organizer following the public schedule only reads public data and access', async ({
  page,
}) => {
  await signIn(page.context());
  const paths: string[] = [];
  const { state } = await tournamentApi(page, { teams: [], stages: [] });
  page.on('request', (request) => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith('/api/tournaments/')) paths.push(path);
  });
  await page.goto('/tournaments/7/dashboard/schedule');
  await expect(page.getByRole('link', { name: 'Organizer view' })).toHaveAttribute(
    'href',
    '/tournaments/7/schedule',
  );
  await expect(page.getByRole('button', { name: /recalculate/i })).toHaveCount(0);
  expect(paths.toSorted()).toEqual(['/api/tournaments/7/access', '/api/tournaments/7/details']);
  const bundle = await page.evaluate(async () => {
    const modulePath = '/src/app/query-client.ts';
    const { queryClient } = await import(/* @vite-ignore */ modulePath);
    return queryClient.getQueryData(['tournament-bundle', '7', true, 1]);
  });
  expect(bundle).toEqual({
    view: 'public',
    canManage: true,
    data: {
      tournament: state.tournament,
      rankings: state.rankings,
      players: [],
      teams: [],
      stages: [],
      standings: {},
    },
  });
});
