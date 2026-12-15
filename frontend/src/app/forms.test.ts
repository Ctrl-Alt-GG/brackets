import { describe, expect, it } from 'vitest';

import { zLocalDateTime } from './forms';

describe('zLocalDateTime', () => {
  it('converts valid datetime-local input to ISO UTC string', () => {
    const parsed = zLocalDateTime.parse('2030-06-01T12:30');
    expect(parsed).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/);
  });

  it('rejects malformed dates cleanly without throwing RangeError', () => {
    const parsed = zLocalDateTime.safeParse('not-a-date');
    expect(parsed.success).toBe(false);
  });
});
