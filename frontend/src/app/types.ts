import * as OpenApi from '../openapi';

declare global {
  interface Window {
    __BRACKET_RUNTIME_CONFIG__?: {
      apiBaseUrl?: string;
    };
  }
}

/** Who is signed in. The session itself is an HttpOnly cookie, which the page can't read. */
export type Session =
  | (Pick<OpenApi.Token, 'name' | 'user_id'> & {
      /** When this browser signed in, which tells its requests apart from an earlier session's. */
      started?: number;
    })
  | null;

/** An organizer can switch views while looking at the same public data as a visitor. */
export type TournamentBundle =
  | { view: 'public'; canManage: boolean; data: OpenApi.TournamentDetails }
  | { view: 'workspace'; data: OpenApi.TournamentWorkspace };

export type FlattenedMatch = {
  stage: OpenApi.StageWithStageItems;
  stageItem: OpenApi.StageItemWithRounds;
  round: OpenApi.RoundWithMatches;
  match: OpenApi.MatchWithDetails | OpenApi.MatchWithDetailsDefinitive;
};
