import {
  cloneElement,
  useEffect,
  useId,
  useRef,
  useState,
  type ComponentProps,
  type ReactElement,
  type ReactNode,
} from 'react';
import { useTranslation } from 'react-i18next';
import { Link, NavLink, useLocation } from 'react-router';

import { LANGUAGES } from './locales';
import type { Session } from './types';
import { loginPath } from './urls';
import { cx } from './utils';

export function PageShell({
  children,
  title,
  actions,
}: {
  actions?: ReactNode;
  children: ReactNode;
  title: string;
}) {
  return (
    <section className="space-y-6">
      <header className="flex flex-col gap-3 border-b border-base-300 pb-4 md:flex-row md:items-end md:justify-between">
        <h1 className="font-display text-2xl font-semibold tracking-tight md:text-3xl">{title}</h1>
        {actions ? <div className="flex flex-wrap items-center gap-3">{actions}</div> : null}
      </header>
      {children}
    </section>
  );
}

export function Surface({
  children,
  className,
  id,
}: {
  children: ReactNode;
  className?: string;
  id?: string;
}) {
  return (
    <section className={cx('card border border-base-300 bg-base-200', className)} id={id}>
      <div className="card-body gap-4 p-4 sm:p-5">{children}</div>
    </section>
  );
}

export function SurfaceHeading({ actions, title }: { actions?: ReactNode; title: string }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="card-title font-display text-xl">{title}</h2>
      {actions}
    </div>
  );
}

/** A small heading for a group of content inside a Surface, set apart from the text below it. */
export function SectionLabel({ children }: { children: ReactNode }) {
  return (
    <h3 className="text-xs font-semibold tracking-wider text-base-content/75 uppercase">
      {children}
    </h3>
  );
}

type ControlProps = Pick<ComponentProps<'input'>, 'aria-describedby' | 'aria-invalid' | 'id'>;

/**
 * A labelled form control with its validation message, or a hint while there is none. The control
 * gets the id the label points to, and the message as its description, so screen readers read it
 * with the control. A field with more than one control, such as `LogoField`, has its own markup.
 */
export function Field({
  children,
  className,
  error,
  hint,
  label,
}: {
  children: ReactElement<ControlProps>;
  className?: string;
  error?: string;
  hint?: string;
  label: string;
}) {
  const id = useId();
  const messageId = `${id}-message`;
  const message = error || hint;

  return (
    <div className={cx('fieldset', className)}>
      <label className="fieldset-legend" htmlFor={id}>
        {label}
      </label>
      {cloneElement(children, {
        'aria-describedby': message ? messageId : undefined,
        'aria-invalid': error ? true : undefined,
        id,
      })}
      {message ? (
        <span
          className={cx('label', error ? 'text-error' : 'whitespace-normal text-base-content/75')}
          id={messageId}
        >
          {message}
        </span>
      ) : null}
    </div>
  );
}

/**
 * The submit button of a form that edits something saved. It stands out while the form has changes
 * that aren't saved yet and stays quiet otherwise, so a page of editors shows what still needs
 * saving.
 */
export function SaveButton({
  children,
  className,
  dirty,
  disabled = false,
}: {
  children: ReactNode;
  className?: string;
  dirty: boolean;
  disabled?: boolean;
}) {
  return (
    <button
      className={cx('btn', dirty ? 'btn-primary' : 'btn-soft', className)}
      disabled={disabled}
      type="submit"
    >
      {children}
    </button>
  );
}

/** A checkbox with its label, and a description that screen readers read after the label. */
export function CheckboxField({
  className,
  description,
  label,
  ...props
}: Omit<ComponentProps<'input'>, 'type'> & { description?: string; label: string }) {
  const id = useId();

  return (
    <label
      className={cx(
        'flex cursor-pointer items-start gap-3 rounded-box border border-base-300 bg-base-100/60 px-3.5 py-2.5 text-sm',
        className,
      )}
    >
      <input
        {...props}
        aria-describedby={description ? `${id}-description` : undefined}
        aria-labelledby={`${id}-label`}
        className="checkbox checkbox-primary checkbox-sm mt-0.5"
        type="checkbox"
      />
      <span className="space-y-1">
        <span className="block" id={`${id}-label`}>
          {label}
        </span>
        {description ? (
          <span className="block text-xs text-base-content/75" id={`${id}-description`}>
            {description}
          </span>
        ) : null}
      </span>
    </label>
  );
}

/**
 * A native `<details>` whose content mounts the first time it opens, and stays mounted afterwards.
 * Tracks open state internally so user toggles stay synced across re-renders, while also opening
 * immediately whenever `open` transitions from false to true (for example on `#hash` deep links).
 */
export function Disclosure({
  children,
  className,
  open = false,
  summary,
}: {
  /** Its content: `collapse-content` elements, which only show as direct children. */
  children: ReactNode;
  className?: string;
  /** Opens it initially, and also opens it if this becomes true later on. */
  open?: boolean;
  summary: ReactNode;
}) {
  const detailsRef = useRef<HTMLDetailsElement>(null);
  const [isOpen, setIsOpen] = useState(open);
  const [mounted, setMounted] = useState(open);
  const [prevOpenProp, setPrevOpenProp] = useState(open);

  if (open !== prevOpenProp) {
    setPrevOpenProp(open);
    if (open) {
      setIsOpen(true);
      setMounted(true);
    }
  }

  useEffect(() => {
    const element = detailsRef.current;
    if (element && element.open !== isOpen) {
      element.open = isOpen;
    }
  }, [isOpen]);

  return (
    <details
      className={className}
      onToggle={(event) => {
        const next = event.currentTarget.open;
        setIsOpen(next);
        if (next) setMounted(true);
      }}
      open={isOpen}
      ref={detailsRef}
    >
      <summary className="collapse-title cursor-pointer">{summary}</summary>
      {mounted ? children : null}
    </details>
  );
}

/**
 * A modal dialog of the page itself, in daisyUI's look, open while `open` is. Escape and a click
 * next to it close it, like its own close button: `onClose` says what closing means.
 * Guards `showModal()` and cleans up on unmount so React StrictMode double-effects never throw
 * `InvalidStateError`.
 */
export function Modal({
  boxClassName,
  children,
  closeLabel,
  labelledBy,
  onClose,
  open = true,
}: {
  boxClassName?: string;
  children: ReactNode;
  /** The name of the backdrop's close button, which only the pointer uses. */
  closeLabel: string;
  /** The id of the dialog's heading. */
  labelledBy?: string;
  onClose: () => void;
  open?: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open) {
      if (!element.open) element.showModal();
    } else if (element.open) {
      element.close();
    }
    return () => {
      if (element.open) element.close();
    };
  }, [open]);

  return (
    <dialog
      aria-labelledby={labelledBy}
      className="modal"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      ref={dialog}
    >
      <div className={cx('modal-box border border-base-300 bg-base-200', boxClassName)}>
        {children}
      </div>
      {/* daisyUI's backdrop: a click next to the dialog closes it too. The keyboard has Escape
          and the dialog's own buttons, so this one is left out of the tab order. */}
      <form className="modal-backdrop" method="dialog">
        <button aria-hidden="true" onClick={onClose} tabIndex={-1} type="submit">
          {closeLabel}
        </button>
      </form>
    </dialog>
  );
}

export function LoadingState({ title }: { title: string }) {
  return (
    <Surface className="min-h-48 justify-center">
      <div className="flex flex-col items-center gap-3 text-base-content/80" role="status">
        <span className="loading loading-spinner loading-lg text-primary" />
        <p>{title}</p>
      </div>
    </Surface>
  );
}

export function ErrorState({
  action,
  error,
  title,
}: {
  action?: ReactNode;
  error: string;
  title: string;
}) {
  return (
    <div className="alert alert-error alert-soft flex-col items-start" role="alert">
      <h2 className="text-lg font-semibold">{title}</h2>
      <p className="text-sm">{error}</p>
      {action}
    </div>
  );
}

export function EmptyState({
  action,
  text,
  title,
}: {
  action?: ReactNode;
  text: string;
  title: string;
}) {
  return (
    <Surface className="text-center">
      <h3 className="font-display text-xl font-semibold">{title}</h3>
      <p className="mx-auto max-w-xl text-sm text-base-content/80">{text}</p>
      {action ? <div className="flex justify-center">{action}</div> : null}
    </Surface>
  );
}

/** The pages where organizers log in or sign up, which don't link to themselves. */
const AUTH_PATHS: ReadonlySet<string> = new Set(['/login', '/create-account']);

export function TopNav({
  currentUserName,
  logoutPending = false,
  onLogout,
  session,
}: {
  currentUserName?: string | null;
  logoutPending?: boolean;
  onLogout: () => void;
  session: Session;
}) {
  const { pathname } = useLocation();
  const { t } = useTranslation();

  return (
    <header className="border-b border-base-300 bg-base-200/95">
      <nav
        aria-label={t('nav.main')}
        className="navbar mx-auto max-w-7xl flex-wrap gap-x-4 gap-y-2 px-4 md:px-6"
      >
        <Link className="flex items-center gap-2.5" to="/">
          <img
            alt=""
            aria-hidden="true"
            className="h-7 w-auto sm:h-8"
            src="/ctrl-alt-gg-mark.svg"
          />
          <span className="font-display text-base font-semibold tracking-tight text-base-content sm:text-lg">
            Ctrl-Alt-GG Bracket
          </span>
        </Link>

        {session ? (
          <div className="order-last flex w-full gap-5 text-sm font-semibold md:order-none md:w-auto">
            {[
              ['/', t('nav.tournaments')],
              ['/roster', t('nav.roster')],
            ].map(([to, label]) => (
              <NavLink
                className={({ isActive }) =>
                  cx(
                    'border-b-2 py-1 transition',
                    isActive
                      ? 'border-primary text-base-content'
                      : 'border-transparent text-base-content/75 hover:text-base-content',
                  )
                }
                end
                key={to}
                to={to}
              >
                {label}
              </NavLink>
            ))}
          </div>
        ) : null}

        <div className="ml-auto flex items-center gap-2">
          <LanguageSelect />
          {session ? (
            <>
              <Link className="btn btn-ghost btn-sm" to="/user">
                {currentUserName ?? t('nav.account')}
              </Link>
              <button
                className="btn btn-ghost btn-sm"
                disabled={logoutPending}
                onClick={onLogout}
                type="button"
              >
                {logoutPending ? t('nav.loggingOut') : t('nav.logOut')}
              </button>
            </>
          ) : AUTH_PATHS.has(pathname) ? null : (
            // Players never need an account, so visitors only get a quiet way in for organizers.
            <Link className="link link-hover text-sm font-semibold" to={loginPath(pathname)}>
              {t('nav.organizerLogin')}
            </Link>
          )}
        </div>
      </nav>
    </header>
  );
}

/** The language of the pages players open. This browser remembers the choice. */
function LanguageSelect() {
  const { i18n, t } = useTranslation();

  return (
    <select
      aria-label={t('nav.language')}
      className="select select-ghost select-sm w-auto"
      onChange={(event) => void i18n.changeLanguage(event.target.value)}
      value={i18n.resolvedLanguage}
    >
      {Object.entries(LANGUAGES).map(([language, name]) => (
        <option key={language} lang={language} value={language}>
          {name}
        </option>
      ))}
    </select>
  );
}
