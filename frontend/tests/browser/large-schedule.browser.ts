import { expect, test } from '@playwright/test';
import {
  bracket,
  inputs,
  match,
  refresh,
  round,
  signIn,
  stage,
  team,
  tournamentApi,
} from './fixtures';

test('the 256 finished editors wait for first expansion and then keep their drafts', async ({
  page,
}) => {
  test.setTimeout(60_000);
  await signIn(page.context());
  const teams = Array.from({ length: 32 }, (_, i) => team(i + 1, `Side ${i + 1}`));
  const slots = teams.map((side, i) => ({
    ...inputs(4, [1])[0],
    team: side,
    team_id: side.id,
    slot: i + 1,
    id: 100 + i,
  }));
  const order = [...slots];
  const rounds = Array.from({ length: 31 }, (_, i) => {
    const matches = Array.from({ length: 16 }, (_value, j) =>
      match(i * 16 + j + 1, i + 1, order[j], order[31 - j], {
        start_time: new Date(Date.UTC(2030, 5, 1, 10, i * 30)).toISOString(),
        duration_minutes: 25,
        played: i < 16,
        stage_item_input1_score: Number(i < 16),
      }),
    );
    order.splice(1, 0, ...order.splice(-1));
    return round(i + 1, 4, matches);
  });
  const group = {
    ...bracket(4),
    inputs: slots,
    rounds,
    team_count: 32,
    type: 'ROUND_ROBIN' as const,
    type_name: 'Round robin',
  };
  await tournamentApi(page, { teams, stages: [stage(1, true, [group])] });
  await page.goto('/tournaments/7/schedule');
  const summary = page.locator('summary').filter({ hasText: 'Finished matches (256)' });
  const finished = page.locator('details').filter({ has: summary });
  const forms = page.locator('form').filter({ has: page.locator('input[aria-label$=" score"]') });
  await expect(forms.first().getByLabel('Side 1 score')).toBeEditable({ timeout: 20000 });
  await expect(finished.locator('form')).toHaveCount(0);
  await expect(forms).toHaveCount(240);
  await summary.press('Enter');
  await expect(finished.locator('form')).toHaveCount(256, { timeout: 15000 });
  const input = finished.getByLabel('Side 1 score').first();
  await input.fill('6');
  await summary.press('Space');
  await refresh(page);
  await summary.press('Enter');
  await expect(input).toHaveValue('6');
});
