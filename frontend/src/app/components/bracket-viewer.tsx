import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import type {
  BracketMatchNode,
  BracketOpponent,
  BracketRoundColumn,
  BracketViewModel,
} from '../bracket-adapter';
import { useTournamentContext } from '../tournament-context';
import { cx } from '../utils';
import { TeamLink } from './team-link';

function ParticipantRow({ isMine, opponent }: { isMine: boolean; opponent: BracketOpponent }) {
  const { isBigScreen } = useTournamentContext();
  const isWinner = opponent.result === 'win';
  const isLoser = opponent.result === 'loss';
  const isKnownTeam = opponent.teamId != null;

  return (
    <div
      className={cx(
        'participant flex items-center justify-between gap-2 px-2.5 py-1.5 text-sm',
        isKnownTeam && !isBigScreen && 'team-link',
        isWinner && 'bg-success/10 font-semibold text-base-content',
        isLoser && 'text-base-content/70',
        !isWinner &&
          !isLoser &&
          (isKnownTeam ? 'text-base-content' : 'text-base-content/70 italic'),
        isMine && 'bg-accent/15',
      )}
    >
      <span className="min-w-0 truncate">
        <TeamLink
          className={cx('block truncate', isWinner && 'font-semibold')}
          teamId={opponent.teamId}
        >
          {opponent.name}
        </TeamLink>
      </span>
      <span
        className={cx(
          'shrink-0 font-mono text-xs tabular-nums',
          isWinner ? 'font-bold text-success' : 'text-base-content/75',
        )}
      >
        {opponent.score != null ? opponent.score : ''}
      </span>
    </div>
  );
}

function BracketMatchCard({ match }: { match: BracketMatchNode }) {
  const { myTeamId } = useTournamentContext();
  const isMine1 = myTeamId != null && match.opponent1.teamId === myTeamId;
  const isMine2 = myTeamId != null && match.opponent2.teamId === myTeamId;
  const involvesMine = isMine1 || isMine2;

  return (
    <article
      className={cx(
        'w-full overflow-hidden rounded-field border bg-base-100 md:w-60',
        involvesMine
          ? 'border-accent ring-1 ring-accent/40'
          : match.status === 'running'
            ? 'border-primary/70'
            : 'border-base-300',
      )}
    >
      <div className="divide-y divide-base-300">
        <ParticipantRow isMine={isMine1} opponent={match.opponent1} />
        <ParticipantRow isMine={isMine2} opponent={match.opponent2} />
      </div>
      {match.games.length > 0 ? (
        <div className="flex flex-wrap gap-x-2 gap-y-0.5 border-t border-base-300 bg-base-200/70 px-2.5 py-1 font-mono text-[11px] text-base-content/75 tabular-nums">
          {match.games.map((game) => (
            <span key={game.gameNumber}>
              {game.mapName ? `${game.mapName} ` : ''}
              {game.score1}-{game.score2}
            </span>
          ))}
        </div>
      ) : null}
    </article>
  );
}

/** Orthogonal SVG bracket connectors linking 2*m feeder matches to m parent matches. */
function BracketConnectors({ fromCount, toCount }: { fromCount: number; toCount: number }) {
  if (fromCount !== toCount * 2 || toCount === 0) {
    return <div aria-hidden="true" className="w-6 shrink-0" />;
  }

  const paths: string[] = [];
  for (let index = 0; index < toCount; index += 1) {
    const yTop = ((2 * index + 0.5) / fromCount) * 100;
    const yBot = ((2 * index + 1.5) / fromCount) * 100;
    const yMid = ((index + 0.5) / toCount) * 100;
    paths.push(`M 0 ${yTop} H 16 V ${yBot} H 0 M 16 ${yMid} H 32`);
  }

  return (
    <div aria-hidden="true" className="hidden w-8 shrink-0 flex-col md:flex">
      {/* Match the round header height so connector slots line up with match rows. */}
      <div className="mb-3 h-5 shrink-0" />
      <svg
        className="h-full w-full flex-1 text-base-content/30"
        preserveAspectRatio="none"
        viewBox="0 0 32 100"
      >
        <path
          d={paths.join(' ')}
          fill="none"
          stroke="currentColor"
          strokeWidth={1.5}
          vectorEffect="non-scaling-stroke"
        />
      </svg>
    </div>
  );
}

function RoundColumn({ round, treeLayout }: { round: BracketRoundColumn; treeLayout: boolean }) {
  return (
    <div className="flex w-full shrink-0 flex-col md:w-auto">
      <h4 className="mb-3 h-5 text-xs font-semibold tracking-wider text-base-content/75 uppercase">
        {round.label}
      </h4>
      <div className={cx('flex flex-1 flex-col', treeLayout ? 'justify-around gap-3' : 'gap-2.5')}>
        {round.matches.map((match) => (
          <div className={cx(treeLayout && 'flex flex-1 items-center')} key={match.id}>
            <BracketMatchCard match={match} />
          </div>
        ))}
      </div>
    </div>
  );
}

/**
 * Declarative tournament bracket and Swiss rounds viewer.
 * Shows a round-switcher bar on narrow mobile viewports so players can jump directly to QF/SF/Final
 * without 2D-panning, and reveals all round columns with SVG connectors on wider screens.
 */
export function BracketViewer({ data }: { data: BracketViewModel }) {
  const { t } = useTranslation();
  const [mobileRoundIndex, setMobileRoundIndex] = useState(0);
  const clampedIndex = Math.min(mobileRoundIndex, Math.max(0, data.rounds.length - 1));
  const isTree = data.kind === 'single_elimination';

  return (
    <div className="space-y-3" data-bracket-viewer="">
      {data.rounds.length > 1 ? (
        <div
          aria-label={t('bracket.roundSwitcher')}
          className="flex gap-1.5 overflow-x-auto pb-1 md:hidden"
          role="tablist"
        >
          {data.rounds.map((round, index) => {
            const active = index === clampedIndex;
            return (
              <button
                aria-selected={active}
                className={cx(
                  'btn btn-xs shrink-0',
                  active ? 'btn-primary' : 'btn-ghost text-base-content/80',
                )}
                key={round.id}
                onClick={() => setMobileRoundIndex(index)}
                role="tab"
                type="button"
              >
                {round.shortLabel}
              </button>
            );
          })}
        </div>
      ) : null}

      <div className="overflow-x-auto pb-2">
        <div className="flex flex-col md:inline-flex md:min-w-full md:flex-row md:items-stretch">
          {data.rounds.map((round, index) => {
            const nextRound = data.rounds[index + 1];
            const visibleOnMobile = data.rounds.length <= 1 || index === clampedIndex;
            return (
              <div
                className={cx(
                  'items-stretch',
                  visibleOnMobile ? 'flex w-full md:w-auto' : 'hidden md:flex',
                )}
                key={round.id}
              >
                <RoundColumn round={round} treeLayout={isTree} />
                {nextRound ? (
                  isTree ? (
                    <BracketConnectors
                      fromCount={round.matches.length}
                      toCount={nextRound.matches.length}
                    />
                  ) : (
                    <div aria-hidden="true" className="hidden w-5 shrink-0 md:block" />
                  )
                ) : null}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
