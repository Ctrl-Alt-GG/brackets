/* Records and a mocked API for the browser tests. The records are checked against the API's
   generated types, so they keep the shape the backend answers with. */

import type { BrowserContext, Page, Route } from '@playwright/test';

import type * as OpenApi from '../../src/openapi';

export const ORIGIN = 'http://127.0.0.1:5188';
export const CREATED = '2026-01-01T00:00:00Z';

export const user = {
  created: CREATED,
  email: 'owner@example.org',
  id: 1,
  name: 'Owner',
} satisfies OpenApi.UserPublic;

export function tournament(overrides: Partial<OpenApi.Tournament> = {}) {
  return {
    created: CREATED,
    dashboard_endpoint: 'summer-cup',
    dashboard_public: true,
    duration_minutes: 30,
    id: 7,
    last_match_end: null,
    logo_path: null,
    margin_minutes: 5,
    matches_played: 0,
    matches_total: 0,
    more_rounds_possible: false,
    name: 'Summer Cup',
    start_time: '2030-06-01T10:00:00Z',
    status: 'OPEN',
    ...overrides,
  } satisfies OpenApi.Tournament;
}

export function team(id: number, name: string) {
  return {
    active: true,
    created: CREATED,
    draws: 0,
    elo_score: '1200',
    id,
    logo_path: null,
    losses: 0,
    name,
    players: [],
    swiss_score: '0',
    tournament_id: 7,
    wins: 0,
  } satisfies OpenApi.TournamentTeamWithPlayers;
}

/** A player of the tournament's lineup, who plays for the team `teamId`. */
export function player(id: number, name: string, teamId = 1) {
  return {
    created: CREATED,
    draws: 0,
    elo_score: '1200',
    id,
    losses: 0,
    name,
    swiss_score: '0',
    team_id: teamId,
    wins: 0,
  } satisfies OpenApi.TournamentPlayer;
}

/** A player of the pool that every tournament shares. */
/**
 * A player of the pool, with their SteamID if they have one. Only the organizers of the player's
 * tournaments see it: for others it isn't `shown`.
 */
export function sharedPlayer(
  id: number,
  name: string,
  steamId64: string | null = null,
  { shown = true } = {},
) {
  return {
    created: CREATED,
    has_steam_id: steamId64 != null,
    id,
    name,
    steam_id64: shown ? steamId64 : null,
  } satisfies OpenApi.PlayerWithSteamId;
}

/**
 * A team of the pool that every tournament shares. By default it has no members and takes part in
 * no tournament.
 */
export function sharedTeam(
  id: number,
  name: string,
  overrides: Partial<OpenApi.TeamWithMembers> = {},
) {
  return {
    created: CREATED,
    id,
    logo_path: null,
    members: [],
    name,
    participations: [],
    ...overrides,
  } satisfies OpenApi.TeamWithMembers;
}

/**
 * The tournament's teams as the pool of every tournament has them: their players are active
 * members, and they take part in the tournament.
 */
export function sharedTeams(tournamentTeams: OpenApi.TournamentTeamWithPlayers[]) {
  return tournamentTeams.map((tournamentTeam) =>
    sharedTeam(tournamentTeam.id, tournamentTeam.name, {
      logo_path: tournamentTeam.logo_path,
      members: tournamentTeam.players.map((member) => ({ active: true, player: member })),
      participations: [
        {
          active: tournamentTeam.active,
          tournament_id: tournamentTeam.tournament_id,
          tournament_name: 'Summer Cup',
          tournament_status: 'OPEN',
        },
      ],
    }),
  );
}

export const teams = ['Alpha', 'Bravo', 'Charlie', 'Delta'].map((name, index) =>
  team(index + 1, name),
);

export function inputs(stageItemId: number, teamIds: number[]) {
  return teamIds.map(
    (teamId, index) =>
      ({
        draws: 0,
        id: stageItemId * 10 + index + 1,
        losses: 0,
        points: '0',
        slot: index + 1,
        stage_item_id: stageItemId,
        team: teams[teamId - 1],
        team_id: teamId,
        tournament_id: 7,
        winner_from_stage_item_id: null,
        winner_position: null,
        wins: 0,
      }) satisfies OpenApi.StageItemInputFinal,
  );
}

export function match(
  id: number,
  roundId: number,
  input1: OpenApi.StageItemInputFinal | null,
  input2: OpenApi.StageItemInputFinal | null,
  overrides: Partial<OpenApi.MatchWithDetails> = {},
) {
  return {
    best_of: null,
    created: CREATED,
    custom_duration_minutes: null,
    custom_margin_minutes: null,
    duration_minutes: 30,
    frozen_best_of: null,
    games: [],
    id,
    margin_minutes: 5,
    played: false,
    revision: 0,
    round_id: roundId,
    scoreless_result: false,
    stage_item_input1: input1,
    stage_item_input1_id: input1?.id ?? null,
    stage_item_input1_score: 0,
    stage_item_input1_winner_from_match_id: null,
    stage_item_input2: input2,
    stage_item_input2_id: input2?.id ?? null,
    stage_item_input2_score: 0,
    stage_item_input2_winner_from_match_id: null,
    start_time: '2030-06-01T10:00:00Z',
    ...overrides,
  } satisfies OpenApi.MatchWithDetails;
}

export function round(
  id: number,
  stageItemId: number,
  matches: OpenApi.MatchWithDetails[],
  overrides: Partial<OpenApi.RoundWithMatches> = {},
) {
  return {
    created: CREATED,
    id,
    is_draft: false,
    matches,
    name: `Round 0${id}`,
    stage_item_id: stageItemId,
    ...overrides,
  } satisfies OpenApi.RoundWithMatches;
}

/** A confirmed game of a series. */
export function game(
  gameNumber: number,
  score1: number,
  score2: number,
  overrides: Partial<OpenApi.MatchGame> = {},
) {
  return {
    game_number: gameNumber,
    has_stats: false,
    map_name: null,
    score1,
    score2,
    ...overrides,
  } satisfies OpenApi.MatchGame;
}

/** A knockout of four teams: two semi-finals and a final that waits for their winners. */
export function bracket(stageItemId = 3) {
  const slots = inputs(stageItemId, [1, 2, 3, 4]);
  return {
    best_of: 1,
    created: CREATED,
    id: stageItemId,
    inputs: slots,
    name: 'Playoffs',
    ranking_id: 1,
    rounds: [
      round(5, stageItemId, [match(1, 5, slots[0], slots[1]), match(2, 5, slots[2], slots[3])], {
        name: 'Round 01',
      }),
      round(
        6,
        stageItemId,
        [
          match(3, 6, null, null, {
            stage_item_input1_winner_from_match_id: 1,
            stage_item_input2_winner_from_match_id: 2,
          }),
        ],
        { name: 'Round 02' },
      ),
    ],
    scoring_mode: 'DIRECT',
    stage_id: 1,
    team_count: 4,
    type: 'SINGLE_ELIMINATION',
    type_name: 'Single elimination',
  } satisfies OpenApi.StageItemWithRounds;
}

export function stage(
  id: number,
  isActive: boolean,
  stageItems: OpenApi.StageItemWithRounds[] = [],
) {
  return {
    created: CREATED,
    custom_duration_minutes: null,
    id,
    is_active: isActive,
    name: `Stage ${id}`,
    stage_items: stageItems,
    tournament_id: 7,
  } satisfies OpenApi.StageWithStageItems;
}

export function ranking(overrides: Partial<OpenApi.Ranking> = {}) {
  return {
    add_score_points: false,
    created: CREATED,
    draw_points: '0.5',
    id: 1,
    loss_points: '0',
    position: 0,
    tournament_id: 7,
    win_points: '1',
    ...overrides,
  } satisfies OpenApi.Ranking;
}

/** What the mocked API answers with. Tests change it to make the server's data change. */
export type ApiState = {
  availableInputs: OpenApi.TournamentWorkspace['available_inputs'];
  canManage: boolean;
  conflicts: OpenApi.ScheduleConflict[];
  nextStageRankings: OpenApi.TournamentWorkspace['next_stage_rankings'];
  organizers: OpenApi.Organizer[];
  players: OpenApi.TournamentPlayer[];
  /** The teams and players every tournament shares. By default the tournament's own. */
  pool?: { players: OpenApi.PlayerWithSteamId[]; teams: OpenApi.TeamWithMembers[] };
  /** MatchZy, for organizers: by default off. */
  matchzy: OpenApi.MatchZyWorkspace;
  /** The tournament's MatchZy settings, by default never set. */
  matchzySettings: OpenApi.MatchZySettings;
  /** What preparing each match for a game server shows, by match id. */
  preparations: Record<number, OpenApi.MatchZyPreparation>;
  /** Players' statistics of each match's games, by match id. */
  scoreboards: Record<number, OpenApi.MatchScoreboard>;
  leaderboard: OpenApi.PlayerLeaderboard;
  rankings: OpenApi.Ranking[];
  stages: OpenApi.StageWithStageItems[];
  standings: OpenApi.TournamentDetails['standings'];
  teams: OpenApi.TournamentTeamWithPlayers[];
  tournament: OpenApi.Tournament;
  /** The home page's list. By default the tournament, which the organizer manages. */
  tournaments?: OpenApi.TournamentWithAccess[];
};

/** A change that the page asked for. */
export type Write = { body: unknown; method: string; path: string };

/** An answer to a change: by default the `SuccessResponse` most changes answer with. */
export type WriteAnswer = { json: unknown; status?: number };

function json(route: Route, data: unknown, status = 200) {
  return route.fulfill({ json: data, status });
}

/**
 * The API of one tournament, for the workspace, the Details pages and the home page. GETs answer
 * from `state` as it is when they arrive. Changes are recorded with their bodies, and `answer`
 * can answer one, or hold it back by returning a promise.
 */
export async function tournamentApi(
  page: Page,
  overrides: Partial<ApiState> = {},
  answer?: (write: Write) => WriteAnswer | undefined | Promise<WriteAnswer | undefined>,
) {
  const state: ApiState = {
    availableInputs: {},
    canManage: true,
    conflicts: [],
    leaderboard: { players: [] },
    matchzy: { enabled: false, runs: {} },
    matchzySettings: {
      enabled: false,
      map_pool: [],
      players_per_team: 5,
      side_type: 'standard',
      tournament_id: 7,
      veto_first: 'team1',
      wingman: false,
    },
    nextStageRankings: {},
    organizers: [{ email: user.email, name: user.name, role: 'OWNER', user_id: user.id }],
    players: [],
    preparations: {},
    rankings: [ranking()],
    scoreboards: {},
    stages: [],
    standings: {},
    teams,
    tournament: tournament(),
    ...overrides,
  };
  const writes: Write[] = [];

  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() !== 'GET') {
      // Files and the fields that come with them are kept as the multipart text they are sent as.
      const isMultipart = request.headers()['content-type']?.startsWith('multipart/') ?? false;
      const body: unknown = isMultipart
        ? { multipart: request.postData() ?? '' }
        : (request.postDataJSON() as unknown);
      const write = { body, method: request.method(), path };
      writes.push(write);
      const reply = (await answer?.(write)) ?? {
        json: { success: true } satisfies OpenApi.SuccessResponse,
      };
      return json(route, reply.json, reply.status);
    }

    const details = {
      players: state.players,
      rankings: state.rankings,
      stages: state.stages,
      standings: state.standings,
      teams: state.teams,
      tournament: state.tournament,
    } satisfies OpenApi.TournamentDetails;
    const pool = state.pool ?? {
      players: state.teams.flatMap((tournamentTeam) =>
        tournamentTeam.players.map((member) => ({
          ...member,
          has_steam_id: false,
          steam_id64: null,
        })),
      ),
      teams: sharedTeams(state.teams),
    };
    const responses: Record<string, unknown> = {
      '/api/players': pool.players,
      '/api/teams': pool.teams,
      '/api/tournaments': state.tournaments ?? [
        { ...state.tournament, can_manage: state.canManage },
      ],
      '/api/tournaments/7': state.tournament,
      '/api/tournaments/7/access': { can_manage: state.canManage },
      '/api/tournaments/7/details': details,
      '/api/tournaments/by-link/summer-cup/details': details,
      '/api/tournaments/7/matchzy': state.matchzySettings,
      '/api/tournaments/7/matchzy/server_key': {
        header: 'X-Bracket-Key',
        key: 'server-upload-key',
        upload_url: 'https://bracket.example.org/api/tournaments/7/matchzy/stats',
      } satisfies OpenApi.MatchZyServerKey,
      '/api/tournaments/7/organizers': state.organizers,
      '/api/tournaments/7/player_stats': state.leaderboard,
      '/api/users/me': user,
    };
    const matchPath = /^\/api\/tournaments\/7\/matches\/(\d+)\/(scoreboard|matchzy)$/.exec(path);
    if (matchPath) {
      const [, matchId, resource] = matchPath;
      const data =
        resource === 'scoreboard'
          ? state.scoreboards[Number(matchId)]
          : state.preparations[Number(matchId)];
      return data
        ? json(route, { data })
        : json(route, { detail: `Could not find match with id ${matchId}` }, 404);
    }
    const command = /^\/api\/tournaments\/7\/matches\/(\d+)\/matchzy\/runs\/(\d+)\/command$/.exec(
      path,
    );
    if (command) {
      const url = `https://bracket.example.org/api/matchzy/tournaments/7/runs/${command[2]}/config`;
      return json(route, {
        data: {
          command: `matchzy_loadmatch_url "${url}" "X-Bracket-Key" "read-token"`,
          header: 'X-Bracket-Key',
          token: 'read-token',
          url,
        } satisfies OpenApi.MatchZyCommand,
      });
    }
    if (path === '/api/tournaments/7/workspace') {
      return state.canManage
        ? json(route, {
            data: {
              ...details,
              available_inputs: state.availableInputs,
              conflicts: state.conflicts,
              matchzy: state.matchzy,
              next_stage_rankings: state.nextStageRankings,
            } satisfies OpenApi.TournamentWorkspace,
          })
        : json(route, { detail: "You don't have access to this tournament" }, 403);
    }
    return Object.hasOwn(responses, path)
      ? json(route, { data: responses[path] })
      : json(route, { detail: `Unexpected request: ${path}` }, 404);
  });

  return { state, writes };
}

/** Signs the browser in, as logging in would: the session cookie and who is signed in. */
export async function signIn(context: BrowserContext, session = 'session', started = 1) {
  await context.addInitScript((startedAt) => {
    localStorage.setItem(
      'bracket:session',
      JSON.stringify({ name: 'Owner', started: startedAt, user_id: 1 }),
    );
  }, started);
  await context.addCookies([
    { httpOnly: true, name: 'bracket_session', url: ORIGIN, value: session },
  ]);
}

/** Refreshes every query, as polling does, without waiting a minute between assertions. */
export async function refresh(page: Page) {
  await page.evaluate(async () => {
    const modulePath = '/src/app/query-client.ts';
    const { queryClient } = await import(/* @vite-ignore */ modulePath);
    await queryClient.invalidateQueries();
  });
}

/** A promise that the test settles: for answers that arrive when the test says so. */
export function deferred() {
  let release!: () => void;
  const promise = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { promise, release };
}
