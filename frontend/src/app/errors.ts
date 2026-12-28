import { getI18n } from 'react-i18next';
import { toast } from 'sonner';

/** A change the organizer decided against, when asked to review it: nothing went wrong. */
export class Cancelled extends Error {}

/** A refusal the API explains with a stable code, besides its message: see `ProblemCode`. */
type ProblemDetail = { code: string; message: string };

type ErrorBody = { detail?: string | ProblemDetail | Array<{ loc: string[]; msg: string }> };

/** Structured HTTP or timeout error thrown by the Fetch API client. */
export class ApiError extends Error {
  readonly code: 'http' | 'timeout' | 'sessionExpired';
  readonly data: unknown;
  readonly headers: Headers | undefined;
  readonly status: number | undefined;

  constructor({
    code = 'http',
    data,
    headers,
    message,
    status,
  }: {
    code?: ApiError['code'];
    data?: unknown;
    headers?: Headers;
    message?: string;
    status?: number;
  }) {
    super(
      message ??
        (code === 'timeout'
          ? 'Request timed out'
          : status != null
            ? `Request failed with status code ${status}`
            : 'Request failed'),
    );
    this.name = 'ApiError';
    this.code = code;
    this.data = data;
    this.headers = headers;
    this.status = status;
  }
}

/** Session expiry has its own recovery UI, including when a save discovers it. */
export function showRequestError(error: unknown) {
  if (
    error instanceof Cancelled ||
    (error instanceof ApiError && error.code === 'sessionExpired')
  ) {
    return;
  }
  toast.error(getErrorMessage(error));
}

export function getResponseStatus(error: unknown): number | undefined {
  return error instanceof ApiError ? error.status : undefined;
}

function errorBody(error: unknown): ErrorBody | null {
  if (error instanceof ApiError && error.data != null && typeof error.data === 'object') {
    return error.data as ErrorBody;
  }
  return null;
}

/** The problem a request was refused with, when the API gave one with a code. */
export function getProblem<T extends ProblemDetail = ProblemDetail>(error: unknown): T | null {
  const detail = errorBody(error)?.detail;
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

  if (error instanceof DOMException && error.name === 'TimeoutError') {
    return t('errors.timeout');
  }

  if (!(error instanceof ApiError)) {
    return error instanceof Error && error.message ? error.message : t('errors.requestFailed');
  }

  // Rate limits say how long to wait; the message follows that, whatever the answer's text.
  if (error.status === 429) {
    const seconds = Number(error.headers?.get('retry-after'));
    return Number.isFinite(seconds) && seconds > 0
      ? t('errors.tooManyAttemptsIn', { count: Math.ceil(seconds / 60) })
      : t('errors.tooManyAttempts');
  }

  const detail = errorBody(error)?.detail;
  if (Array.isArray(detail) && detail.length > 0) {
    // "Value error, " is how the API prefixes the message of its own checks.
    return detail[0].msg.replace(/^Value error, /, '');
  }
  if (typeof detail === 'string' && detail) return detail;
  const problem = getProblem(error);
  if (problem?.message) return problem.message;

  // A change can still have been saved when its answer didn't arrive in time.
  if (error.code === 'timeout') {
    return t('errors.timeout');
  }

  return t('errors.requestFailed');
}
