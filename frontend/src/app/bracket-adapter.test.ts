import { describe, expect, it } from 'vitest';
import { getI18n } from 'react-i18next';

import type * as OpenApi from '../openapi';
import { roundLabel, shortRoundLabel, toBracketViewModel } from './bracket-adapter';

const { t } = getI18n();

type Match = OpenApi.MatchWithDetailsDefinitive;

function match(id: number, overrides: Partial<Match> = {}) {
  return {
    games: [],
    id,
    played: false,
    stage_item_input1: null,
    stage_item_input1_id: null,
    stage_item_input1_score: 0,
    stage_item_input1_winner_from_match_id: null,
    stage_item_input2: null,
    stage_item_input2_id: null,
    stage_item_input2_score: 0,
    stage_item_input2_winner_from_match_id: null,
    ...overrides,
  } as Match;
}

function stageItem(
  rounds: Match[][],
  type: OpenApi.StageItemWithRounds['type'] = 'SINGLE_ELIMINATION',
) {
  return {
    id: 1,
    inputs: [1, 2, 3, 4].map((id) => ({
      id,
      team: { name: `Team ${id}` },
      team_id: id + 100,
    })),
    name: 'Playoffs',
    rounds: rounds.map((matches, index) => ({ id: index + 1, is_draft: false, matches })),
    team_count: 4,
    type,
  } as unknown as OpenApi.StageItemWithRounds;
}

describe('toBracketViewModel', () => {
  it('draws nothing before the matches exist', () => {
    expect(toBracketViewModel(stageItem([]), new Map(), t)).toBeNull();
  });

  it('keeps real teams whose names equal the placeholder label', () => {
    const item = stageItem([[match(1, { stage_item_input1_id: 1, stage_item_input2_id: 2 })]]);
    const first = item.inputs[0];
    if ('team' in first) first.team.name = 'TBD';
    const data = toBracketViewModel(item, new Map(), t);

    expect(data?.rounds[0].matches[0].opponent1.name).toBe('TBD');
    expect(data?.rounds[0].matches[0].opponent1.teamId).toBe(101);
  });

  it('lists the teams, and leaves an undecided competitor open', () => {
    const final = match(3, {
      stage_item_input1_id: 1,
      stage_item_input1_winner_from_match_id: 1,
      stage_item_input2_winner_from_match_id: 2,
    });
    const semiFinals = [
      match(1, {
        played: true,
        stage_item_input1_id: 1,
        stage_item_input1_score: 2,
        stage_item_input2_id: 2,
        stage_item_input2_score: 1,
      }),
      match(2, { stage_item_input1_id: 3, stage_item_input2_id: 4 }),
    ];

    const data = toBracketViewModel(stageItem([semiFinals, [final]]), new Map(), t);

    expect(data?.rounds.map((round) => round.label)).toEqual(['Semi-finals', 'Final']);
    expect(data?.rounds[0].matches[0].status).toBe('finished');
    expect(data?.rounds[0].matches[0].opponent1).toMatchObject({
      name: 'Team 1',
      result: 'win',
      score: 2,
      teamId: 101,
    });
    expect(data?.rounds[0].matches[0].opponent2).toMatchObject({
      name: 'Team 2',
      result: 'loss',
      score: 1,
      teamId: 102,
    });
    // No score is shown for a match without a result: 0-0 would read as one.
    expect(data?.rounds[0].matches[1].status).toBe('ready');
    expect(data?.rounds[0].matches[1].opponent1.score).toBeNull();
    expect(data?.rounds[1].matches[0].status).toBe('waiting');
    expect(data?.rounds[1].matches[0].opponent2).toMatchObject({
      inputId: null,
      name: 'TBD',
      teamId: null,
    });
  });

  it('orders every round by where its competitors come from, so the connectors line up', () => {
    const quarterFinals = [match(11), match(12), match(13), match(14)];
    const semiFinals = [
      // Stored first, but fed by the lower half of the bracket.
      match(21, {
        stage_item_input1_winner_from_match_id: 13,
        stage_item_input2_winner_from_match_id: 14,
      }),
      match(22, {
        stage_item_input1_winner_from_match_id: 11,
        stage_item_input2_winner_from_match_id: 12,
      }),
    ];

    const data = toBracketViewModel(stageItem([quarterFinals, semiFinals]), new Map(), t);

    expect(data?.rounds[1].matches.map((entry) => entry.id)).toEqual([22, 21]);
  });

  it('marks a Swiss stage item as swiss so columns render without tree connectors', () => {
    const data = toBracketViewModel(stageItem([[match(1)]], 'SWISS'), new Map(), t);

    expect(data?.kind).toBe('swiss');
  });
});

describe('roundLabel', () => {
  it('names knockout rounds by how far they are from the final', () => {
    expect(roundLabel('single_elimination', 4, 4, t)).toBe('Final');
    expect(roundLabel('single_elimination', 3, 4, t)).toBe('Semi-finals');
    expect(roundLabel('single_elimination', 2, 4, t)).toBe('Quarter-finals');
    expect(roundLabel('single_elimination', 1, 4, t)).toBe('Round of 16');
    expect(roundLabel('single_elimination', 1, 5, t)).toBe('Round of 32');
    expect(shortRoundLabel('single_elimination', 2, 4, t)).toBe('QF');
    expect(shortRoundLabel('single_elimination', 3, 4, t)).toBe('SF');
  });

  it('numbers the rounds of a Swiss stage item', () => {
    expect(roundLabel('swiss', 3, 5, t)).toBe('Round 3');
    expect(shortRoundLabel('swiss', 3, 5, t)).toBe('R3');
  });
});
