import type { TFunction } from 'i18next';

import * as OpenApi from '../openapi';
import {
  hasTeam,
  inputLabel,
  isBracket,
  isScored,
  isSeriesUnderway,
  stageItemName,
} from './matches';

type Match = OpenApi.MatchWithDetails | OpenApi.MatchWithDetailsDefinitive;
type StageItemInput =
  | OpenApi.StageItemInputTentative
  | OpenApi.StageItemInputFinal
  | OpenApi.StageItemInputEmpty;

export type BracketOpponent = {
  inputId: number | null;
  teamId: number | null;
  name: string;
  score: number | null;
  result: 'win' | 'loss' | 'draw' | null;
};

export type BracketGameSummary = {
  gameNumber: number;
  mapName: string | null;
  score1: number;
  score2: number;
};

export type BracketMatchNode = {
  id: number;
  matchNumber: number;
  status: 'waiting' | 'ready' | 'running' | 'finished';
  opponent1: BracketOpponent;
  opponent2: BracketOpponent;
  games: BracketGameSummary[];
};

export type BracketRoundColumn = {
  id: number;
  index: number;
  label: string;
  shortLabel: string;
  matches: BracketMatchNode[];
};

export type BracketViewModel = {
  stageItemId: number;
  title: string;
  kind: 'single_elimination' | 'swiss';
  rounds: BracketRoundColumn[];
};

/**
 * The heading of one round column, in the language of the page. Knockout rounds are named by how
 * far they are from the final (Final, Semi-finals, Quarter-finals, Round of 16...). Swiss rounds
 * are numbered.
 */
export function roundLabel(
  kind: 'single_elimination' | 'swiss',
  roundNumber: number,
  roundCount: number,
  t: TFunction,
) {
  if (kind === 'swiss') return t('round.number', { number: roundNumber });
  const roundsLeft = roundCount - roundNumber;
  if (roundsLeft === 0) return t('round.final');
  if (roundsLeft === 1) return t('round.semiFinals');
  if (roundsLeft === 2) return t('round.quarterFinals');
  if (roundsLeft === 3) return t('round.roundOf16');
  if (roundsLeft === 4) return t('round.roundOf32');
  return t('round.roundOf', { count: 2 ** (roundsLeft + 1) });
}

/** Short label for compact mobile round-switcher pills. */
export function shortRoundLabel(
  kind: 'single_elimination' | 'swiss',
  roundNumber: number,
  roundCount: number,
  t: TFunction,
) {
  if (kind === 'swiss') return `R${roundNumber}`;
  const roundsLeft = roundCount - roundNumber;
  if (roundsLeft === 0) return t('round.final');
  if (roundsLeft === 1) return 'SF';
  if (roundsLeft === 2) return 'QF';
  return `R${2 ** (roundsLeft + 1)}`;
}

/**
 * Orders each knockout round by the earlier round's match positions that feed into it, so SVG
 * connectors align cleanly without crossing lines regardless of database row order.
 */
function orderRound(matches: Match[], previousOrder: Map<number, number>) {
  const position = (match: Match) => {
    const parents = [
      match.stage_item_input1_winner_from_match_id,
      match.stage_item_input2_winner_from_match_id,
    ]
      .map((id) => (id == null ? undefined : previousOrder.get(id)))
      .filter((value): value is number => value != null);

    return parents.length > 0 ? Math.min(...parents) : Number.MAX_SAFE_INTEGER;
  };

  return matches.toSorted((left, right) => position(left) - position(right) || left.id - right.id);
}

function buildOpponent(
  inputId: number | null,
  input: StageItemInput | null,
  score: number,
  opponentScore: number,
  played: boolean,
  stageItemsById: Map<number, OpenApi.StageItemWithRounds>,
  t: TFunction,
): BracketOpponent {
  const name = input != null ? inputLabel(input, stageItemsById, t) : t('common.undecided');
  const teamId = hasTeam(input) ? input.team_id : null;
  if (!played) {
    return { inputId, name, result: null, score: null, teamId };
  }
  const result = score > opponentScore ? 'win' : score < opponentScore ? 'loss' : 'draw';
  return { inputId, name, result, score, teamId };
}

function matchNodeStatus(match: Match): BracketMatchNode['status'] {
  if (isScored(match)) return 'finished';
  if (isSeriesUnderway(match)) return 'running';
  if (match.stage_item_input1_id != null && match.stage_item_input2_id != null) return 'ready';
  return 'waiting';
}

export function toBracketViewModel(
  stageItem: OpenApi.StageItemWithRounds,
  stageItemsById: Map<number, OpenApi.StageItemWithRounds>,
  t: TFunction,
): BracketViewModel | null {
  const rounds = stageItem.rounds
    .filter((round) => !round.is_draft)
    .toSorted((left, right) => left.id - right.id);
  if (rounds.length === 0) return null;

  const inputById = new Map(stageItem.inputs.map((input) => [input.id, input] as const));
  const kind: BracketViewModel['kind'] = isBracket(stageItem) ? 'single_elimination' : 'swiss';
  let previousOrder = new Map<number, number>();
  let totalMatches = 0;

  const columns: BracketRoundColumn[] = rounds.map((round, roundIndex) => {
    const ordered =
      roundIndex === 0 || kind === 'swiss'
        ? round.matches.toSorted((left, right) => left.id - right.id)
        : orderRound(round.matches, previousOrder);
    previousOrder = new Map(ordered.map((match, index) => [match.id, index]));

    const matches: BracketMatchNode[] = ordered.map((match, matchIndex) => {
      totalMatches += 1;
      const played = isScored(match);
      const input1 =
        match.stage_item_input1_id != null
          ? (inputById.get(match.stage_item_input1_id) ?? match.stage_item_input1 ?? null)
          : (match.stage_item_input1 ?? null);
      const input2 =
        match.stage_item_input2_id != null
          ? (inputById.get(match.stage_item_input2_id) ?? match.stage_item_input2 ?? null)
          : (match.stage_item_input2 ?? null);

      return {
        games: (match.games ?? []).map((game) => ({
          gameNumber: game.game_number,
          mapName: game.map_name ?? null,
          score1: game.score1,
          score2: game.score2,
        })),
        id: match.id,
        matchNumber: matchIndex + 1,
        opponent1: buildOpponent(
          match.stage_item_input1_id,
          input1,
          match.stage_item_input1_score,
          match.stage_item_input2_score,
          played,
          stageItemsById,
          t,
        ),
        opponent2: buildOpponent(
          match.stage_item_input2_id,
          input2,
          match.stage_item_input2_score,
          match.stage_item_input1_score,
          played,
          stageItemsById,
          t,
        ),
        status: matchNodeStatus(match),
      };
    });

    const roundNumber = roundIndex + 1;
    return {
      id: round.id,
      index: roundIndex,
      label: roundLabel(kind, roundNumber, rounds.length, t),
      matches,
      shortLabel: shortRoundLabel(kind, roundNumber, rounds.length, t),
    };
  });

  if (totalMatches === 0) return null;

  return {
    kind,
    rounds: columns,
    stageItemId: stageItem.id,
    title: stageItemName(stageItem, t),
  };
}
