import { lazy, Suspense } from 'react';
import { useTranslation } from 'react-i18next';

import * as OpenApi from '../../openapi';
import { inputLabel, inputTeamId, isBracket, isScoredPerGame } from '../matches';
import { useTournamentContext } from '../tournament-context';

// Only organizers enter results, so the forms and their validation load when one of them needs it.
const ScoreForm = lazy(() =>
  import('./score-form').then((module) => ({ default: module.ScoreForm })),
);
const SeriesEditor = lazy(() =>
  import('./series-editor').then((module) => ({ default: module.SeriesEditor })),
);

/**
 * The result of a match, to be entered where the organizer is looking at the match: its score, or
 * the score of each of its games when its stage item is scored per game.
 */
export function MatchScoreEditor({
  match,
  stageItem,
  stageItemsById,
  tournamentId,
}: {
  match: OpenApi.MatchWithDetails | OpenApi.MatchWithDetailsDefinitive;
  stageItem: OpenApi.StageItemWithRounds;
  stageItemsById: Map<number, OpenApi.StageItemWithRounds>;
  tournamentId: number;
}) {
  const { t } = useTranslation();
  const { matchzy } = useTournamentContext();
  if (!matchzy) return null;
  const label1 = inputLabel(match.stage_item_input1, stageItemsById, t);
  const label2 = inputLabel(match.stage_item_input2, stageItemsById, t);
  // A form starts over when the match gets other teams.
  const key = `${match.id}:${inputTeamId(match.stage_item_input1)}:${inputTeamId(match.stage_item_input2)}`;

  return (
    <Suspense fallback={<span className="loading loading-spinner loading-sm" />}>
      {isScoredPerGame(stageItem) ? (
        <SeriesEditor
          key={key}
          label1={label1}
          label2={label2}
          match={match}
          matchzy={matchzy}
          stageItem={stageItem}
          tournamentId={tournamentId}
        />
      ) : (
        <ScoreForm
          allowsDraw={!isBracket(stageItem)}
          key={key}
          label1={label1}
          label2={label2}
          match={match}
          tournamentId={tournamentId}
        />
      )}
    </Suspense>
  );
}
