import { matchQuery, MutationCache, QueryClient, type QueryKey } from '@tanstack/react-query';
import { toast } from 'sonner';

import {
  getAuthFeaturesApiAuthFeaturesGetQueryKey,
  getMatchMatchzyApiTournamentsTournamentIdMatchesMatchIdMatchzyGetQueryKey,
  getMatchScoreboardApiTournamentsTournamentIdMatchesMatchIdScoreboardGetQueryKey,
  getPlayerStatsApiTournamentsTournamentIdPlayerStatsGetQueryKey,
  getTournamentsApiTournamentsGetQueryKey,
  getUserApiUsersMeGetQueryKey,
} from '../openapi/@tanstack/react-query.gen';
import { getProblem, getResponseStatus, showRequestError } from './errors';
import { TOURNAMENT_BUNDLE_QUERY_KEY } from './api';
import type { TournamentBundle } from './types';

declare module '@tanstack/react-query' {
  interface Register {
    mutationMeta: {
      /**
       * The queries that the change makes out of date, matched by key prefix. Without it, all of
       * them except who is signed in and what the server offers, which only the account pages
       * change, and which they name.
       */
      invalidates?: QueryKey[] | (() => QueryKey[]);
      /** Shown once the server has saved the change. */
      successMessage?: string;
    };
  }
}

function matchesAny(queryKeys: QueryKey[]) {
  return (query: Parameters<typeof matchQuery>[1]) =>
    queryKeys.some((queryKey) => matchQuery({ queryKey }, query));
}

export const queryClient: QueryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: (count, error) => count < 1 && getResponseStatus(error) !== 401 },
  },
  // A change can show up on any page, so by default every query is refreshed after it. The change
  // is done once the server has saved it; the refresh follows in the background. A page whose
  // refresh fails keeps its data and says that it may be out of date.
  mutationCache: new MutationCache({
    onError: (error) => {
      showRequestError(error);
      // Someone else changed it meanwhile, or a game server sent the game's statistics: the page
      // shows what is there now, to edit again.
      const code = getProblem(error)?.code;
      if (code === 'stale_revision' || code === 'stats_conflict') {
        void queryClient.invalidateQueries();
      }
    },
    onSuccess: (_data, _variables, _context, mutation) => {
      const { invalidates, successMessage } = mutation.meta ?? {};
      if (successMessage) toast.success(successMessage);
      const keys = typeof invalidates === 'function' ? invalidates() : invalidates;
      const unaffected = matchesAny([
        getUserApiUsersMeGetQueryKey(),
        getAuthFeaturesApiAuthFeaturesGetQueryKey(),
      ]);
      void queryClient.invalidateQueries({
        predicate: keys ? matchesAny(keys) : (query) => !unaffected(query),
      });
    },
  }),
});

/**
 * A group result changes standings but never reseeds other matches automatically.
 * Knockouts can change other lineups, game servers and schedules, so refresh broadly.
 * Resolve numeric and shared views at save time, including those opened during the write.
 */
export function scoreInvalidations(tournamentId: number, matchId: number, knockout: boolean) {
  if (knockout) return undefined;
  return (): QueryKey[] => {
    const path = { tournament_id: tournamentId, match_id: matchId };
    const views = queryClient.getQueriesData<TournamentBundle>({
      queryKey: TOURNAMENT_BUNDLE_QUERY_KEY,
    });
    return [
      ...views
        .filter(([, data]) => !data || data.data.tournament.id === tournamentId)
        .map(([key]) => key),
      getTournamentsApiTournamentsGetQueryKey(),
      getMatchMatchzyApiTournamentsTournamentIdMatchesMatchIdMatchzyGetQueryKey({ path }),
      getMatchScoreboardApiTournamentsTournamentIdMatchesMatchIdScoreboardGetQueryKey({ path }),
      getPlayerStatsApiTournamentsTournamentIdPlayerStatsGetQueryKey({
        path: { tournament_id: tournamentId },
      }),
    ];
  };
}
