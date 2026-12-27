import { useState } from 'react';
import { Link } from 'react-router-dom';

import { useLanguage } from '../contexts/LanguageContext';
import { useDependencyEffect } from '../hooks/useMountEffect';
import { type KoboDelivery, v1Api, V1ApiError } from '../services/v1Api';

export function useKoboDelivery(enabled: boolean) {
  const [delivery, setDelivery] = useState<KoboDelivery | null>(null);
  const [revision, setRevision] = useState(0);
  useDependencyEffect(() => {
    if (!enabled) {
      setDelivery(null);
      return undefined;
    }
    let current = true;
    const load = () => {
      void v1Api
        .koboDelivery()
        .then((result) => {
          if (current) setDelivery(result);
        })
        .catch(() => {
          if (current) setDelivery(null);
        });
    };
    load();
    window.addEventListener('focus', load);
    return () => {
      current = false;
      window.removeEventListener('focus', load);
    };
  }, [enabled, revision]);
  return { delivery, refresh: () => setRevision((value) => value + 1) };
}

interface Props {
  delivery: KoboDelivery | null;
  bookId: number;
  refresh: () => void;
  compact?: boolean;
}

export function KoboDeliveryStatus({ delivery, bookId, refresh, compact }: Props) {
  const { t, language } = useLanguage();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const item = delivery?.books.find((book) => book.book_id === bookId);
  if (!delivery) return <span>{t('catalogDetail.koboActive')}</span>;
  if (!delivery.enabled) return <Link to="/settings?tab=kobo">{t('delivery.disabled')}</Link>;
  if (!delivery.paired)
    return (
      <span>
        {t('delivery.unpaired')}{' '}
        {!compact && (
          <Link to="/settings?tab=kobo" className="underline">
            {t('delivery.link')}
          </Link>
        )}
      </span>
    );
  const when = item?.updated_at ? new Date(item.updated_at) : null;
  return (
    <div className="min-w-0 space-y-1 wrap-anywhere" aria-live="polite">
      {!compact && delivery.device_label && <p>{delivery.device_label}</p>}
      <p>{t(`delivery.${item?.status ?? 'selected'}`)}</p>
      {item && item.status !== 'selected' && when && Number.isFinite(when.getTime()) && (
        <time className="block text-xs" dateTime={item.updated_at}>
          {when.toLocaleString(language === 'nl' ? 'nl-NL' : 'en-US', {
            dateStyle: 'medium',
            timeStyle: 'short',
          })}
        </time>
      )}
      {item?.reason && <p>{t(`delivery.${item.reason}`)}</p>}
      {item && item.status !== 'selected' && (!compact || item.status === 'skipped') && (
        <button
          type="button"
          className="rounded border border-(--border-muted) px-2 py-1 text-xs disabled:opacity-50"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            setError('');
            void v1Api
              .retryKoboBook(bookId)
              .then(refresh)
              .catch((cause: unknown) =>
                setError(
                  cause instanceof V1ApiError && cause.code === 'retry_later'
                    ? t('delivery.wait')
                    : t('common.loadFailed'),
                ),
              )
              .finally(() => setBusy(false));
          }}
        >
          {busy ? t('common.loading') : t('delivery.retry')}
        </button>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
