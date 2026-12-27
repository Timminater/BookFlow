import { useState } from 'react';

import { useLanguage } from '../contexts/LanguageContext';
import { useDependencyEffect } from '../hooks/useMountEffect';
import { requestV1 } from '../services/v1Api';

type Filters = { q: string; format: string; sort: string; file_state: string; reading: string };
type Shelf = { id?: number; version?: number; name: string; kobo: boolean; filters: Filters };
type Book = { id: number; title: string };
type Preview = { add: Book[]; remove: Book[]; members: Book[] };
type Result = { items: Shelf[]; preview: Preview; saved: boolean };
const button =
  'min-h-10 rounded-lg border border-(--border-muted) px-3 py-2 text-sm hover:bg-(--hover-surface) disabled:opacity-50';

export function SmartShelves({
  filters,
  koboEnabled,
  apply,
  refresh,
}: {
  filters: Filters;
  koboEnabled: boolean;
  apply: (filters: Filters) => void;
  refresh: () => void;
}) {
  const { t } = useLanguage();
  const filterLabels: Record<string, string> = {
    'needs-files': t('shelves.missingFiles'),
    'with-files': t('shelves.withFiles'),
    finished: t('shelves.finished'),
    reading: t('shelves.inProgress'),
    unread: t('shelves.unread'),
  };
  const [items, setItems] = useState<Shelf[]>([]);
  const [draft, setDraft] = useState<Shelf | null>(null);
  const [pending, setPending] = useState<{ preview: Preview; remove: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  useDependencyEffect(() => {
    let live = true;
    void requestV1<{ items: Shelf[] }>('/library/shelves')
      .then((response) => {
        if (live) setItems(response.items);
      })
      .catch(() => {
        if (live) setError(true);
      });
    return () => {
      live = false;
    };
  }, []);
  const edit = (shelf: Shelf | null) => {
    setDraft(shelf);
    setPending(null);
    setError(false);
  };
  const save = async (remove = false) => {
    if (!draft || busy) return;
    setBusy(true);
    setError(false);
    try {
      const response = await requestV1<Result>('/library/shelves', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...draft, delete: remove, confirm: pending?.preview }),
      });
      if (response.saved) {
        setItems(response.items);
        edit(null);
        refresh();
      } else setPending({ preview: response.preview, remove });
    } catch {
      setError(true);
      setPending(null);
    } finally {
      setBusy(false);
    }
  };
  const newShelf = () => edit({ name: '', filters, kobo: false });
  const submitLabel = pending?.remove ? t('shelves.confirmRemoval') : t('shelves.save');
  return (
    <section className="mb-5 space-y-3" aria-label={t('shelves.myShelves')}>
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label={t('shelves.readingStatus')}
          className={button}
          value={filters.reading}
          onChange={(event) => apply({ ...filters, reading: event.target.value })}
        >
          <option value="">{t('shelves.allReadingStatuses')}</option>
          <option value="unread">{t('shelves.unread')}</option>
          <option value="reading">{t('shelves.inProgress')}</option>
          <option value="finished">{t('shelves.finished')}</option>
        </select>
        {items.map((item) => (
          <div key={item.id} className="flex max-w-full items-center rounded-xl bg-violet-500/10">
            <button
              type="button"
              className="min-w-0 px-3 py-2 text-sm wrap-anywhere"
              onClick={() => apply(item.filters)}
            >
              {item.name}
              {item.kobo ? ' · Kobo' : ''}
            </button>
            <button
              type="button"
              className="size-10 shrink-0"
              aria-label={t('shelves.edit') + item.name}
              onClick={() => edit(item)}
            >
              •••
            </button>
          </div>
        ))}
        <button className={button} type="button" onClick={newShelf}>
          + {t('shelves.saveFiltersAsShelf')}
        </button>
      </div>
      {draft && (
        <form
          className="bookflow-panel grid gap-3 rounded-2xl p-4 text-sm"
          onSubmit={(event) => {
            event.preventDefault();
            void save(pending?.remove);
          }}
        >
          <fieldset
            disabled={busy || !!pending}
            className="flex min-w-0 flex-wrap items-center gap-3"
          >
            <label className="grid min-w-0 gap-1">
              {t('shelves.shelfName')}
              <input
                required
                maxLength={80}
                className={button + ' w-full'}
                value={draft.name}
                onChange={(event) => setDraft({ ...draft, name: event.target.value })}
              />
            </label>
            {(koboEnabled || draft.kobo) && (
              <label className="flex min-h-11 items-center gap-2">
                <input
                  type="checkbox"
                  checked={draft.kobo}
                  onChange={(event) => setDraft({ ...draft, kobo: event.target.checked })}
                />
                {t('shelves.alsoSyncAsAKoboCollection')}
              </label>
            )}
            {draft.id && (
              <button
                type="button"
                className={button}
                onClick={() => setDraft({ ...draft, filters })}
              >
                {t('shelves.useCurrentFilters')}
              </button>
            )}
          </fieldset>
          <p>
            {[
              draft.filters.q,
              draft.filters.format.toUpperCase(),
              filterLabels[draft.filters.file_state],
              filterLabels[draft.filters.reading],
            ]
              .filter(Boolean)
              .join(' · ') || t('shelves.allBooksInMyLibrary')}
          </p>
          {pending && (
            <div aria-live="polite" className="space-y-2">
              <strong>
                {pending.remove
                  ? t('shelves.removeThisShelfYourBooksStay')
                  : t('shelves.reviewChanges')}
              </strong>
              {draft.kobo && !pending.remove && (
                <p>{t('shelves.theCollectionFollowsYourFiltersAutomatically')}</p>
              )}
              {(['members', 'add', 'remove'] as const).map((key) => {
                const books = pending.preview[key];
                return books.length > 0 ? (
                  <details key={key} open={key !== 'members'}>
                    <summary className="cursor-pointer">
                      {
                        {
                          members: t('shelves.inThisCollection'),
                          add: t('shelves.addToKobo'),
                          remove: t('shelves.removeFromKobo'),
                        }[key]
                      }{' '}
                      ({books.length})
                    </summary>
                    <ul className="max-h-44 overflow-auto pl-2">
                      {books.map((book) => (
                        <li key={book.id}>{book.title}</li>
                      ))}
                    </ul>
                  </details>
                ) : null;
              })}
              {!pending.preview.add.length && !pending.preview.remove.length && (
                <p>{t('shelves.yourKoboBookSelectionStaysThe')}</p>
              )}
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            <button
              type="submit"
              disabled={busy || !draft.name.trim()}
              className="min-h-10 rounded-lg bg-violet-700 px-4 font-semibold text-white disabled:opacity-60"
            >
              {pending ? submitLabel : t('shelves.preview')}
            </button>
            {draft.id && !pending && (
              <button
                className={button}
                type="button"
                disabled={busy}
                onClick={() => void save(true)}
              >
                {t('shelves.deleteShelf')}
              </button>
            )}
            <button type="button" className={button} disabled={busy} onClick={() => edit(null)}>
              {t('shelves.cancel')}
            </button>
          </div>
        </form>
      )}
      {error && <p role="alert">{t('shelves.couldNotUpdateShelvesCheckThe')}</p>}
    </section>
  );
}
