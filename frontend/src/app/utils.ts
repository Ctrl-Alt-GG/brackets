import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';

export function cx(...values: ClassValue[]) {
  return twMerge(clsx(values));
}

/** Deep structural equality for plain JSON-like form values (primitives, arrays, objects). */
export function deepEqual(left: unknown, right: unknown): boolean {
  if (Object.is(left, right)) return true;
  if (left == null || right == null || typeof left !== 'object' || typeof right !== 'object') {
    return false;
  }
  if (Array.isArray(left) || Array.isArray(right)) {
    if (!Array.isArray(left) || !Array.isArray(right) || left.length !== right.length) {
      return false;
    }
    return left.every((value, index) => deepEqual(value, right[index]));
  }
  const leftObj = left as Record<string, unknown>;
  const rightObj = right as Record<string, unknown>;
  const keys = Object.keys(leftObj);
  if (keys.length !== Object.keys(rightObj).length) return false;
  return keys.every(
    (key) => Object.hasOwn(rightObj, key) && deepEqual(leftObj[key], rightObj[key]),
  );
}

/** Groups items by a key, keeping the order in which the keys first appear. */
export function groupBy<T, K>(items: T[], key: (item: T) => K) {
  const groups = new Map<K, T[]>();
  for (const item of items) {
    const group = groups.get(key(item));
    if (group) group.push(item);
    else groups.set(key(item), [item]);
  }
  return groups;
}

export function sortTeamsByName<T extends { name: string }>(teams: T[]) {
  return teams.toSorted((left, right) => left.name.localeCompare(right.name));
}
