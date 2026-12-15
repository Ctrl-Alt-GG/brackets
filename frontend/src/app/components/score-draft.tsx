import { useEffect, useRef, useState } from 'react';
import { type DefaultValues, type FieldValues, type Resolver, useForm } from 'react-hook-form';

import { useOrganizerTranslation } from '../organizer-locales';
import { deepEqual as equal } from '../utils';

/**
 * Both scores, map and result intent are one edit of the same revision. A refresh may
 * replace a clean form, but a dirty form can only change its revision after review.
 * The editor's React key identifies the match, ordered teams and (if any) game number.
 */
export function useScoreDraft<T extends FieldValues>({
  values,
  revision,
  resolver,
  extraDirty = false,
}: {
  values: T;
  revision: number;
  resolver: Resolver<T>;
  extraDirty?: boolean;
}) {
  const form = useForm<T>({ defaultValues: values as DefaultValues<T>, resolver });
  const {
    getValues,
    reset,
    formState: { isDirty },
  } = form;
  const [base, setBase] = useState(revision);
  const server = useRef({ revision, values });
  const pending = useRef<T | null>(null);
  const [review, setReview] = useState(false);

  useEffect(() => {
    if (server.current.revision === revision && equal(values, server.current.values)) return;
    server.current = { revision, values };
    if (isDirty || extraDirty || pending.current) {
      setReview(true);
    } else {
      reset(values);
      setBase(revision);
    }
  }, [extraDirty, isDirty, reset, revision, values]);

  function accept(keep: boolean) {
    const entered = getValues();
    setBase(revision);
    reset(values);
    if (keep) reset(entered, { keepDefaultValues: true });
    setReview(false);
  }

  return {
    ...form,
    revision: base,
    review: review ? accept : null,
    saveCallbacks: {
      onMutate() {
        pending.current = getValues();
      },
      onSuccess() {
        const sent = pending.current;
        pending.current = null;
        if (!sent) return;
        const entered = getValues();
        const refreshed = server.current.revision !== base;
        reset(refreshed ? server.current.values : sent);
        if (!equal(entered, sent)) {
          reset(entered, { keepDefaultValues: true });
        } else {
          setBase(server.current.revision);
          setReview(false);
        }
      },
      onError() {
        pending.current = null;
      },
    },
  };
}

export function ScoreReview({ saved, accept }: { saved: string; accept: (keep: boolean) => void }) {
  const { t } = useOrganizerTranslation();
  return (
    <div role="alert" className="col-span-full flex flex-wrap items-center gap-2 text-sm">
      <span>{t('score.changed', { score: saved })}</span>
      <button className="btn btn-sm" type="button" onClick={() => accept(false)}>
        {t('score.reload')}
      </button>
      <button className="btn btn-sm" type="button" onClick={() => accept(true)}>
        {t('score.keep')}
      </button>
    </div>
  );
}
