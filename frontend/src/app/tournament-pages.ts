// Declaration order is tab order. The suffix is relative to the workspace or Details root.
// A workspace page without a public counterpart requires login even to open the link.
export const tournamentPages = {
  overview: {
    view: 'workspace',
    suffix: '',
    label: 'workspace.overview',
    counterpart: 'dashboard',
  },
  players: { view: 'workspace', suffix: '/players', label: 'workspace.players', counterpart: null },
  teams: {
    view: 'workspace',
    suffix: '/teams',
    label: 'workspace.teams',
    counterpart: 'dashboard-teams',
  },
  stages: {
    view: 'workspace',
    suffix: '/stages',
    label: 'workspace.stages',
    counterpart: 'dashboard-standings',
  },
  schedule: {
    view: 'workspace',
    suffix: '/schedule',
    label: 'workspace.schedule',
    counterpart: 'dashboard-schedule',
  },
  rankings: {
    view: 'workspace',
    suffix: '/rankings',
    label: 'workspace.standings',
    counterpart: 'dashboard-standings',
  },
  settings: {
    view: 'workspace',
    suffix: '/settings',
    label: 'workspace.settings',
    counterpart: null,
  },
  dashboard: { view: 'public', suffix: '', label: 'tournament.overview', counterpart: 'overview' },
  'dashboard-schedule': {
    view: 'public',
    suffix: '/schedule',
    label: 'tournament.schedule',
    counterpart: 'schedule',
  },
  'dashboard-standings': {
    view: 'public',
    suffix: '/standings',
    label: 'tournament.standings',
    counterpart: 'rankings',
  },
  'dashboard-bracket': {
    view: 'public',
    suffix: '/bracket',
    label: 'tournament.bracket',
    counterpart: 'stages',
  },
  'dashboard-teams': {
    view: 'public',
    suffix: '/teams',
    label: 'tournament.teams',
    counterpart: 'teams',
  },
  'dashboard-team': { view: 'public', suffix: '/teams/:teamId', label: null, counterpart: 'teams' },
  'dashboard-stats': {
    view: 'public',
    suffix: '/stats',
    label: 'tournament.stats',
    counterpart: 'overview',
  },
  'dashboard-present-schedule': {
    view: 'screen',
    suffix: '/present/schedule',
    label: 'tournament.nowAndNext',
    counterpart: 'dashboard-schedule',
  },
  'dashboard-present-standings': {
    view: 'screen',
    suffix: '/present/standings',
    label: 'tournament.standings',
    counterpart: 'dashboard-standings',
  },
  'dashboard-present-bracket': {
    view: 'screen',
    suffix: '/present/bracket',
    label: 'tournament.bracket',
    counterpart: 'dashboard-bracket',
  },
} as const;

export type TournamentSection = keyof typeof tournamentPages;
export const tournamentSections = Object.keys(tournamentPages) as TournamentSection[];

export function counterpartSuffix(section: TournamentSection) {
  const { counterpart } = tournamentPages[section];
  return counterpart === null ? null : tournamentPages[counterpart].suffix;
}
