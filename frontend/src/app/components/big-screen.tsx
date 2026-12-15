import { QRCodeSVG } from 'qrcode.react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router';

import { useServerNow } from '../clock';
import { formatTime } from '../format';
import { useIdle, useInterval } from '../hooks';
import { cx } from '../utils';

/** Kept with a big screen's history entry when a page opens it. */
type BigScreenState = { openedFromPage?: boolean } | null;

/** How long the exit stays visible after the last mouse, touch or keyboard input. */
const EXIT_VISIBLE_MS = 3_000;

/** Seconds each view stays on screen when auto-cycling is enabled. */
const AUTO_CYCLE_MS = 20_000;
const NO_CYCLE_PATHS: string[] = [];

/** Opens a big screen, which can then return to this page. */
export function BigScreenLink({ to }: { to: string }) {
  const { t } = useTranslation();

  return (
    <Link
      className="btn btn-ghost btn-sm"
      state={{ openedFromPage: true } satisfies BigScreenState}
      to={to}
    >
      {t('common.bigScreen')}
    </Link>
  );
}

/**
 * Pinned 1080p venue header: tournament logo, title, live clock, data freshness indicator,
 * scannable QR code to open the public bracket on phones, optional auto-cycling across
 * Schedule -> Standings -> Bracket, and an auto-hiding exit button.
 */
export function BigScreenHeader({
  cyclePaths = NO_CYCLE_PATHS,
  dataUpdatedAt,
  fallbackExitPath,
  logoUrl,
  publicUrl,
  stale = false,
  title,
}: {
  /** Routes to cycle through when unattended auto-cycle mode is turned on. */
  cyclePaths?: string[];
  /** Timestamp (ms) of the last successful data load. */
  dataUpdatedAt?: number;
  /** Where the exit leads when the big screen wasn't opened from a page, as from a bookmark. */
  fallbackExitPath: string;
  logoUrl?: string | null;
  /** Public tournament URL rendered as a scannable QR code badge. */
  publicUrl?: string;
  stale?: boolean;
  title: string;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const state = location.state as BigScreenState;
  const idle = useIdle(EXIT_VISIBLE_MS);
  const now = useServerNow(15_000);
  const [localNow, setLocalNow] = useState(Date.now);
  useInterval(() => setLocalNow(Date.now()), 15_000);

  const canCycle = cyclePaths.length > 1;
  const cycling = canCycle && searchParams.get('cycle') === '1';

  useEffect(() => {
    if (!cycling || cyclePaths.length < 2) return;
    const currentIndex = cyclePaths.indexOf(location.pathname);
    const nextPath = cyclePaths[(currentIndex + 1) % cyclePaths.length];
    const timer = window.setTimeout(() => {
      void navigate(`${nextPath}?cycle=1`, { replace: true, state });
    }, AUTO_CYCLE_MS);
    return () => window.clearTimeout(timer);
  }, [cycling, cyclePaths, location.pathname, navigate, state]);

  const ageSeconds =
    dataUpdatedAt && dataUpdatedAt > 0
      ? Math.max(0, Math.floor((localNow - dataUpdatedAt) / 1000))
      : 0;
  const freshnessText =
    ageSeconds < 5
      ? t('bigScreen.updatedJustNow')
      : ageSeconds < 60
        ? t('bigScreen.updatedSecondsAgo', { count: ageSeconds })
        : t('bigScreen.updatedMinutesAgo', { count: Math.floor(ageSeconds / 60) });

  return (
    <header className="flex flex-wrap items-center justify-between gap-4 border-b border-base-300 pb-4">
      <div className="flex min-w-0 items-center gap-3">
        {logoUrl ? (
          <img alt="" className="size-12 shrink-0 rounded-field object-contain" src={logoUrl} />
        ) : null}
        <div className="min-w-0">
          <h1 className="truncate font-display text-3xl font-semibold tracking-tight md:text-4xl">
            {title}
          </h1>
          <div className="mt-1 flex flex-wrap items-center gap-3 text-sm text-base-content/80">
            <span className="font-mono text-base font-semibold text-base-content tabular-nums">
              {formatTime(new Date(now))}
            </span>
            <span className="inline-flex items-center gap-1.5 text-xs text-base-content/75">
              <span
                aria-hidden="true"
                className={cx('status status-xs', stale ? 'status-warning' : 'status-success')}
              />
              {freshnessText}
            </span>
          </div>
        </div>
      </div>

      <div className="flex items-center gap-4">
        <div className="flex flex-col items-end gap-1.5">
          {/* Keep Exit as the first focusable control in the header for keyboard users. */}
          <button
            className={cx(
              'link link-hover text-sm text-base-content/80 transition-opacity duration-500',
              idle && 'opacity-0 focus-visible:opacity-100',
            )}
            onClick={() => {
              // The page that opened the big screen is the entry before it: going back returns
              // there, scrolled where it was, and leaves no extra entry in the history.
              if (state?.openedFromPage) void navigate(-1);
              else void navigate(fallbackExitPath);
            }}
            type="button"
          >
            {t('tournament.exitBigScreen')}
          </button>
          {canCycle ? (
            <button
              className={cx(
                'btn btn-xs transition-opacity duration-500',
                cycling ? 'btn-primary' : 'btn-ghost text-base-content/80',
                idle && 'opacity-0 focus-visible:opacity-100',
              )}
              onClick={() => {
                const next = new URLSearchParams(searchParams);
                if (cycling) next.delete('cycle');
                else next.set('cycle', '1');
                setSearchParams(next, { replace: true, state });
              }}
              type="button"
            >
              {cycling ? t('bigScreen.stopCycle') : t('bigScreen.autoCycle')}
            </button>
          ) : null}
        </div>

        {publicUrl ? (
          <div className="hidden items-center gap-2.5 rounded-box border border-base-300 bg-base-200 p-2 sm:flex">
            <QRCodeSVG
              bgColor="#ffffff"
              className="rounded-selector"
              fgColor="#000000"
              marginSize={1}
              size={56}
              title={publicUrl}
              value={publicUrl}
            />
            <span className="max-w-24 text-xs leading-tight text-base-content/80">
              {t('bigScreen.scanQr')}
            </span>
          </div>
        ) : null}
      </div>
    </header>
  );
}
