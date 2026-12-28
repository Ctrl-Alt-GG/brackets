import { useCallback, useEffect, useRef, useState } from 'react';

import type { Session } from './types';

const SESSION_KEY = 'bracket:session';
const LOCAL_STORAGE_EVENT = 'bracket:local-storage';

export function readLocalStorageValue<T>(key: string, defaultValue: T): T {
  if (typeof window === 'undefined') return defaultValue;
  try {
    const raw = window.localStorage.getItem(key);
    return raw == null ? defaultValue : (JSON.parse(raw) as T);
  } catch {
    return defaultValue;
  }
}

/**
 * State persisted to `localStorage`, synced across components in the same tab and across tabs.
 * Reads synchronously on first render so pages know immediately what to load.
 */
export function useLocalStorage<T>(key: string, defaultValue: T) {
  const [value, setValueState] = useState<T>(() => readLocalStorageValue(key, defaultValue));
  const defaultRef = useRef(defaultValue);
  useEffect(() => {
    defaultRef.current = defaultValue;
  }, [defaultValue]);

  // Keep in sync when `key` changes (e.g. navigating between tournaments for `useMyTeam`).
  const [trackedKey, setTrackedKey] = useState(key);
  if (trackedKey !== key) {
    setTrackedKey(key);
    setValueState(readLocalStorageValue(key, defaultValue));
  }

  useEffect(() => {
    const sync = () => setValueState(readLocalStorageValue(key, defaultRef.current));
    const onStorage = (event: StorageEvent) => {
      if (event.key === null || event.key === key) sync();
    };
    const onLocal = (event: Event) => {
      if ((event as CustomEvent<string>).detail === key) sync();
    };
    window.addEventListener('storage', onStorage);
    window.addEventListener(LOCAL_STORAGE_EVENT, onLocal);
    return () => {
      window.removeEventListener('storage', onStorage);
      window.removeEventListener(LOCAL_STORAGE_EVENT, onLocal);
    };
  }, [key]);

  const setValue = useCallback(
    (next: T | ((previous: T) => T)) => {
      // Publish before React renders. Other requests can finish in the same tick, and a state
      // updater may run during render when notifying other components would be unsafe.
      const resolved =
        typeof next === 'function'
          ? (next as (previous: T) => T)(readLocalStorageValue(key, defaultRef.current))
          : next;
      try {
        if (resolved === undefined) window.localStorage.removeItem(key);
        else window.localStorage.setItem(key, JSON.stringify(resolved));
      } catch {
        // Storage may be unavailable in private browsing or full quota.
      }
      setValueState(resolved);
      window.dispatchEvent(new CustomEvent(LOCAL_STORAGE_EVENT, { detail: key }));
    },
    [key],
  );

  return [value, setValue] as const;
}

/** Run `callback` every `delayMs` milliseconds while `delayMs` is a positive number. */
export function useInterval(callback: () => void, delayMs: number | null) {
  const saved = useRef(callback);
  useEffect(() => {
    saved.current = callback;
  }, [callback]);

  useEffect(() => {
    if (delayMs == null || delayMs <= 0) return;
    const id = window.setInterval(() => saved.current(), delayMs);
    return () => window.clearInterval(id);
  }, [delayMs]);
}

const IDLE_EVENTS = ['mousemove', 'mousedown', 'keydown', 'touchstart', 'wheel', 'scroll'] as const;

/** Becomes `true` after `timeoutMs` with no pointer, keyboard, touch, or scroll activity. */
export function useIdle(timeoutMs: number) {
  const [idle, setIdle] = useState(false);

  useEffect(() => {
    let timer = window.setTimeout(() => setIdle(true), timeoutMs);
    const reset = () => {
      setIdle(false);
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setIdle(true), timeoutMs);
    };
    for (const eventName of IDLE_EVENTS) {
      window.addEventListener(eventName, reset, { passive: true });
    }
    return () => {
      window.clearTimeout(timer);
      for (const eventName of IDLE_EVENTS) {
        window.removeEventListener(eventName, reset);
      }
    };
  }, [timeoutMs]);

  return idle;
}

export function useSession() {
  return useLocalStorage<Session>(SESSION_KEY, null);
}

export function readSession() {
  return readLocalStorageValue<Session>(SESSION_KEY, null);
}

/** The team a visitor picked as their own, remembered per tournament in this browser. */
export function useMyTeam(tournamentId: number) {
  return useLocalStorage<number | null>(`bracket:my-team:${tournamentId}`, null);
}
