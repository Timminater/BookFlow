import { useLanguage } from '../contexts/LanguageContext';
import type { TranslationKey } from '../i18n/translations';
import type { StatusData } from '../types';

interface AdminDownloadsPageProps {
  status: StatusData;
  onCancel: (id: string) => void;
  onRetry: (id: string) => void;
  onOpenRequest: (requestId: number) => void;
  onRefresh: () => void;
}

const buckets: Array<[keyof StatusData, TranslationKey]> = [
  ['queued', 'interactiveSearch.status.queued'],
  ['resolving', 'downloadList.resolving'],
  ['locating', 'downloadList.locating'],
  ['downloading', 'requestList.downloading'],
  ['complete', 'interactiveSearch.status.completed'],
  ['error', 'interactiveSearch.status.failed'],
  ['cancelled', 'catalogDetail.request.cancelled'],
];

export const AdminDownloadsPage = ({
  status,
  onCancel,
  onRetry,
  onOpenRequest,
  onRefresh,
}: AdminDownloadsPageProps) => {
  const { t } = useLanguage();
  const active = buckets.filter(([key]) => Object.keys(status[key] ?? {}).length > 0);
  return (
    <section className="pb-16">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold">Downloads</h1>
          <p className="mt-2 text-sm opacity-65">{t('downloadList.description')}</p>
        </div>
        <button
          type="button"
          className="rounded-md border border-(--border-muted) px-3 py-2 text-sm"
          onClick={onRefresh}
        >
          {t('requestList.refresh')}
        </button>
      </div>
      <div className="mt-6 space-y-6">
        {!active.length && (
          <p className="bookflow-panel rounded-xl p-5 text-sm">{t('downloadList.empty')}</p>
        )}
        {active.map(([key, label]) => {
          const items = Object.entries(status[key] ?? {});
          return (
            <details key={key} open>
              <summary className="cursor-pointer font-semibold">
                {t(label)} <span className="text-sm font-normal opacity-55">({items.length})</span>
              </summary>
              <div className="mt-2 space-y-2">
                {items.map(([id, book]) => (
                  <article
                    key={id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-(--border-muted) p-3 wrap-anywhere"
                  >
                    <div>
                      <p className="font-medium">{book.title || t('library.untitled')}</p>
                      <p className="text-xs opacity-60">
                        {book.author || t('common.unknownAuthor')}
                        {book.status_message ? ` · ${book.status_message}` : ''}
                      </p>
                    </div>
                    <div className="flex gap-2">
                      {!['complete', 'error', 'cancelled'].includes(key) && (
                        <button
                          type="button"
                          className="rounded border border-red-500/40 px-3 py-1.5 text-xs text-red-800 focus-visible:outline-2 focus-visible:outline-offset-2 dark:text-red-200"
                          onClick={() => onCancel(id)}
                        >
                          {t('common.cancel')}
                        </button>
                      )}
                      {(key === 'error' || key === 'cancelled') &&
                        book.retry_available === true && (
                          <button
                            type="button"
                            className="rounded border border-(--border-muted) px-3 py-1.5 text-xs"
                            onClick={() => onRetry(id)}
                          >
                            {t('downloadList.retry')}
                          </button>
                        )}
                      {(key === 'error' || key === 'cancelled') &&
                        book.retry_available !== true &&
                        typeof book.request_id === 'number' &&
                        book.request_id > 0 && (
                          <button
                            type="button"
                            className="rounded border border-(--border-muted) px-3 py-1.5 text-xs"
                            onClick={() => {
                              if (typeof book.request_id === 'number')
                                onOpenRequest(book.request_id);
                            }}
                          >
                            {t('downloadList.open')}
                          </button>
                        )}
                    </div>
                  </article>
                ))}
              </div>
            </details>
          );
        })}
      </div>
    </section>
  );
};
