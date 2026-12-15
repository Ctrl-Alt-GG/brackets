/*
 * Changes to results that take back more than the result itself, such as games that stop counting
 * or a later match's result, are only saved once the organizer has seen exactly what they take
 * back. The API refuses them with the consequences and their digest; sending the change again with
 * the digest saves it, as long as nothing changed meanwhile.
 */

import type { MutationFunction } from '@tanstack/react-query';
import type { TFunction } from 'i18next';

import * as OpenApi from '../openapi';
import { confirm } from './confirm';
import { Cancelled, getProblem } from './errors';
import { organizerT } from './organizer-locales';

type ImpactProblem = OpenApi.ImpactProblem;

function teams(names: Array<string | null>, t: TFunction<'organizer'>) {
  return names.map((name) => name ?? t('impact.undecided')).join(' - ');
}

/** The consequences of a change, one per line. */
export function describeImpact(impact: OpenApi.CorrectionImpact, t: TFunction<'organizer'>) {
  const lines: string[] = [];
  for (const game of impact.voided_games) {
    const score = [game.map_name, `${game.score1}-${game.score2}`].filter(Boolean).join(' ');
    lines.push(
      t(game.has_stats ? 'impact.voidedGameWithStatistics' : 'impact.voidedGame', {
        number: game.game_number,
        score,
      }),
    );
  }
  if (impact.retired_run_id != null) {
    lines.push(t('impact.retiredRun', { run: impact.retired_run_id }));
  }
  if (impact.dropped_statistics > 0) {
    lines.push(t('impact.droppedStatistics', { count: impact.dropped_statistics }));
  }
  for (const match of impact.matches) {
    const details = [
      t('impact.match', {
        after: teams(match.teams_after, t),
        before: teams(match.teams_before, t),
      }),
      match.played
        ? t('impact.matchResult', {
            score: `${match.stage_item_input1_score}-${match.stage_item_input2_score}`,
          })
        : null,
      match.games > 0 ? t('impact.matchGames', { count: match.games }) : null,
      match.statistics > 0 ? t('impact.matchStatistics', { count: match.statistics }) : null,
      match.run_id != null ? t('impact.matchRun') : null,
    ];
    lines.push(details.filter(Boolean).join(' '));
  }
  for (const qualifier of impact.qualifiers) {
    const namesakes = qualifier.team_after === qualifier.team_before;
    lines.push(
      qualifier.team_after == null
        ? t('impact.qualifierNobody', {
            before: qualifier.team_before,
            position: qualifier.position,
          })
        : t('impact.qualifier', {
            after: namesakes
              ? t('impact.teamWithId', { name: qualifier.team_after, id: qualifier.team_after_id })
              : qualifier.team_after,
            before: namesakes
              ? t('impact.teamWithId', {
                  name: qualifier.team_before,
                  id: qualifier.team_before_id,
                })
              : qualifier.team_before,
            position: qualifier.position,
          }),
    );
  }
  return lines;
}

/**
 * `mutationFn`, which shows the consequences the API names and sends the change again once the
 * organizer agrees to them. `acknowledge` adds their digest to the change. Deciding against it
 * rejects with `Cancelled`, which no message reports.
 */
export function withImpactReview<TData, TVariables>(
  mutationFn: MutationFunction<TData, TVariables> | undefined,
  acknowledge: (variables: TVariables, digest: string) => TVariables,
): MutationFunction<TData, TVariables> {
  if (!mutationFn) throw new Error('A result command needs its mutation function');
  return async (variables, context) => {
    try {
      return await mutationFn(variables, context);
    } catch (error) {
      const problem = getProblem<ImpactProblem>(error);
      if (problem?.code !== 'impact_not_acknowledged') throw error;
      const agreed = await confirm({
        confirmLabel: organizerT('impact.confirm'),
        destructive: true,
        message: (
          <>
            <p>{organizerT('impact.intro')}</p>
            <ul className="list-disc space-y-1 pl-5">
              {describeImpact(problem.impact, organizerT).map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </>
        ),
      });
      if (!agreed) throw new Cancelled();
      return mutationFn(acknowledge(variables, problem.impact.digest), context);
    }
  };
}

/** For changes whose body carries the digest. */
export function acknowledgeInBody<TVariables extends { body: object }>(
  variables: TVariables,
  digest: string,
): TVariables {
  return { ...variables, body: { ...variables.body, acknowledged_impact: digest } };
}

/** For changes without a body, whose query carries the digest. */
export function acknowledgeInQuery<TVariables extends { query: object }>(
  variables: TVariables,
  digest: string,
): TVariables {
  return { ...variables, query: { ...variables.query, acknowledged_impact: digest } };
}
