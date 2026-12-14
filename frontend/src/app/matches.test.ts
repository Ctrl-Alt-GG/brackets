import series from '../../../test-data/series.json';
import { getI18n } from 'react-i18next';
import { describe, expect, it } from 'vitest';

import {
  matchWinner,
  roundName,
  seriesLength,
  seriesState,
  stageItemName,
  stageName,
} from './matches';
import { match } from './test-fixtures';

function games(...scores: Array<[number, number]>) {
  return scores.map(([score1, score2]) => ({ score1, score2 }));
}

describe('seriesState', () => {
  it('ends a series once the lead is more than the games left', () => {
    expect(seriesState(games([13, 7], [13, 10]), 3)).toEqual({
      counted: 2,
      decided: true,
      wins1: 2,
      wins2: 0,
    });
    expect(seriesState(games([13, 7], [7, 13]), 3).decided).toBe(false);
  });

  it('uses up a game with a draw, which counts for neither team', () => {
    expect(seriesState(games([13, 7], [15, 15], [12, 12]), 3)).toEqual({
      counted: 3,
      decided: true,
      wins1: 1,
      wins2: 0,
    });
    expect(seriesState(games([13, 7], [7, 13]), 2).decided).toBe(true);
  });

  it("doesn't count games after the one that decided the series", () => {
    expect(seriesState(games([13, 7], [13, 7], [7, 13]), 3).counted).toBe(2);
  });
});

describe('seriesLength', () => {
  it("is the kept length, then the match's own, then the stage item's", () => {
    const stageItem = { best_of: 3 };

    expect(seriesLength(match(), stageItem)).toBe(3);
    expect(seriesLength(match({ best_of: 5 }), stageItem)).toBe(5);
    expect(seriesLength(match({ best_of: 5, frozen_best_of: 1 }), stageItem)).toBe(1);
  });
});

describe('matchWinner', () => {
  it('has no winner without a result', () => {
    expect(matchWinner(match({ stage_item_input1_score: 0 }))).toBeNull();
  });

  it('tells a goalless draw from a match that was not played', () => {
    expect(matchWinner(match({ played: true }))).toBe('draw');
  });

  it('names the side with the higher score', () => {
    const played = { played: true, stage_item_input1_score: 1, stage_item_input2_score: 3 };

    expect(matchWinner(match(played))).toBe(2);
  });
});

describe('the names the site gives', () => {
  const english = getI18n().getFixedT('en');
  const hungarian = getI18n().getFixedT('hu');

  it('are shown in the language of the page', () => {
    expect(roundName({ name: 'Round 03' }, hungarian)).toBe('3. forduló');
    expect(roundName({ name: 'Round 03' }, english)).toBe('Round 03');
    expect(stageName({ name: 'Stage' }, hungarian)).toBe('Szakasz');
    expect(stageItemName({ name: 'Round Robin', type: 'ROUND_ROBIN' }, hungarian)).toBe(
      'Körmérkőzés',
    );
    expect(stageItemName({ name: 'Swiss', type: 'SWISS' }, english)).toBe('Swiss');
  });

  it('leave the names organizers gave as they are', () => {
    expect(roundName({ name: 'Döntő' }, english)).toBe('Döntő');
    expect(stageName({ name: 'Csoportkör' }, english)).toBe('Csoportkör');
    expect(stageItemName({ name: 'Upper bracket', type: 'SINGLE_ELIMINATION' }, hungarian)).toBe(
      'Upper bracket',
    );
    // Only the default of the stage item's own format counts.
    expect(stageItemName({ name: 'Swiss', type: 'ROUND_ROBIN' }, hungarian)).toBe('Swiss');
  });
});

it('matches every API series history, including games after a clinch', async () => {
  // Byte order and enumeration match tests/unit_tests/series_test.py.
  const bytes: number[] = [];
  for (let bestOf = 1; bestOf <= series.maxBestOf; bestOf += 1) {
    for (let length = 0; length <= bestOf; length += 1) {
      for (let code = 0; code < series.games.length ** length; code += 1) {
        const history = Array.from(
          { length },
          (_, i) =>
            series.games[
              Math.floor(code / series.games.length ** (length - 1 - i)) % series.games.length
            ],
        );
        const { wins1, wins2, counted, decided } = seriesState(history, bestOf);
        bytes.push(wins1, wins2, counted, Number(decided));
      }
    }
  }
  expect(bytes.length).toBe(series.histories * 4);
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', Uint8Array.from(bytes)));
  expect(Array.from(digest, (byte) => byte.toString(16).padStart(2, '0')).join('')).toBe(
    series.sha256,
  );
});
