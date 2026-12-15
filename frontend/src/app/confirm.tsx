import { useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Modal } from './ui';

export type ConfirmOptions = {
  /** What is about to happen, as a question, or the paragraphs that lead up to it. */
  message: ReactNode;
  /** The button that goes ahead, named after what it does. */
  confirmLabel: string;
  /** For what can't be undone: the button that goes ahead is red. */
  destructive?: boolean;
};

type PendingConfirmation = {
  options: ConfirmOptions;
  resolve: (confirmed: boolean) => void;
};

let activeListener: ((request: PendingConfirmation) => void) | null = null;
const pendingQueue: PendingConfirmation[] = [];

/**
 * Opens the app-mounted confirmation dialog and resolves to whether the organizer confirmed.
 * Runs inside the React Router and i18next tree with no detached React root.
 */
export function confirm(options: ConfirmOptions): Promise<boolean> {
  return new Promise<boolean>((resolve) => {
    const request: PendingConfirmation = { options, resolve };
    if (activeListener) activeListener(request);
    else pendingQueue.push(request);
  });
}

/**
 * Mounted once inside `RootLayout` so confirmation dialogs share the main React tree, router,
 * and translations. Cancel is placed first so pressing Enter does not trigger destructive actions.
 */
export function ConfirmDialogHost() {
  const { i18n } = useTranslation();
  const [queue, setQueue] = useState<PendingConfirmation[]>(() =>
    pendingQueue.splice(0, pendingQueue.length),
  );

  useEffect(() => {
    const enqueue = (request: PendingConfirmation) => setQueue((items) => [...items, request]);
    activeListener = enqueue;
    return () => {
      if (activeListener === enqueue) activeListener = null;
    };
  }, []);

  const current = queue[0];
  if (!current) return null;

  const { confirmLabel, destructive = false, message } = current.options;
  // Organizer namespace loads lazily; fall back to plain Cancel/Mégse if not yet registered.
  const cancelLabel = i18n.exists('organizer:common.cancel')
    ? i18n.t('organizer:common.cancel')
    : i18n.resolvedLanguage === 'hu'
      ? 'Mégse'
      : 'Cancel';

  const settle = (confirmed: boolean) => {
    current.resolve(confirmed);
    setQueue((items) => items.slice(1));
  };

  return (
    <Modal boxClassName="space-y-3" closeLabel={cancelLabel} onClose={() => settle(false)} open>
      <div className="space-y-2 text-sm text-base-content/90">
        {typeof message === 'string' ? <p>{message}</p> : message}
      </div>
      <div className="modal-action">
        <button className="btn btn-ghost btn-sm" onClick={() => settle(false)} type="button">
          {cancelLabel}
        </button>
        <button
          className={destructive ? 'btn btn-error btn-sm' : 'btn btn-primary btn-sm'}
          onClick={() => settle(true)}
          type="button"
        >
          {confirmLabel}
        </button>
      </div>
    </Modal>
  );
}
