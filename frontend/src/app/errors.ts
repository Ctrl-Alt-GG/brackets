import { isAxiosError } from 'axios';
import { getI18n } from 'react-i18next';

/** A change the organizer decided against, when asked to review it: nothing went wrong. */
export class Cancelled extends Error {}

/** A refusal the API explains with a stable code, besides its message: see `ProblemCode`. */
type ProblemDetail = { code: string; message: string };

type ErrorBody = { detail?: string | ProblemDetail | Array<{ loc: string[]; msg: string }> };

/** The problem a request was refused with, when the API gave one with a code. */
export function getProblem<T extends ProblemDetail = ProblemDetail>(error: unknown): T | null {
  if (!isAxiosError<ErrorBody>(error)) return null;
  const detail = error.response?.data?.detail;
  return detail != null && typeof detail === 'object' && !Array.isArray(detail) && 'code' in detail
    ? (detail as T)
    : null;
}

/**
 * What went wrong with a request, in words an organizer can act on, in the page's language. The
 * API writes its own messages in the language the page asks for.
 */
export function getErrorMessage(error: unknown) {
  const { t } = getI18n();
  if (!isAxiosError<ErrorBody>(error)) {
    return error instanceof Error && error.message ? error.message : t('errors.requestFailed');
  }

  const response = error.response;
  // Rate limits say how long to wait; the message follows that, whatever the answer's text.
  if (response?.status === 429) {
    const seconds = Number(response.headers?.['retry-after']);
    return Number.isFinite(seconds) && seconds > 0
      ? t('errors.tooManyAttemptsIn', { count: Math.ceil(seconds / 60) })
      : t('errors.tooManyAttempts');
  }

  const detail = response?.data?.detail;
  if (Array.isArray(detail) && detail.length > 0) {
    // "Value error, " is how the API prefixes the message of its own checks.
    return detail[0].msg.replace(/^Value error, /, '');
  }
  if (typeof detail === 'string' && detail) return detail;
  const problem = getProblem(error);
  if (problem?.message) return problem.message;

  // A change can still have been saved when its answer didn't arrive in time.
  if (error.code === 'ECONNABORTED' || error.code === 'ETIMEDOUT') {
    return t('errors.timeout');
  }

  // Axios's own message, such as "Network Error", is in English.
  return t('errors.requestFailed');
}
