import { describe, expect, it } from 'vitest';

import { deepEqual, groupBy } from './utils';

describe('groupBy', () => {
  it('keeps the groups and their items in the order they appear', () => {
    const groups = groupBy(['b1', 'a1', 'b2', 'c1', 'a2'], (item) => item[0]);

    expect([...groups]).toEqual([
      ['b', ['b1', 'b2']],
      ['a', ['a1', 'a2']],
      ['c', ['c1']],
    ]);
  });
});

describe('deepEqual', () => {
  it('compares primitives, arrays, and nested plain objects recursively', () => {
    expect(deepEqual({ a: [1, { b: 'x' }], c: null }, { a: [1, { b: 'x' }], c: null })).toBe(true);
    expect(deepEqual({ a: [1, 2] }, { a: [1, 3] })).toBe(false);
    expect(deepEqual({ a: 1 }, { a: 1, b: undefined })).toBe(false);
    expect(deepEqual(Number.NaN, Number.NaN)).toBe(true);
    expect(deepEqual(new Date('2030-06-01T10:00:00Z'), new Date('2030-06-01T10:00:00Z'))).toBe(
      true,
    );
  });
});
