import { useRef, useState } from 'react';

import { useLanguage } from '../../contexts/LanguageContext';
import { useMountEffect } from '../../hooks/useMountEffect';
import type { ReaderAdapter, ReaderCheckpoint, ReaderProgress, ReaderSearchHit } from '../types';

interface ReaderLookupProps {
  mode: 'search' | 'history';
  adapter: ReaderAdapter;
  progress?: ReaderProgress | null;
  estimated: boolean;
  onClose: () => void;
  onPreview: (cfi: string) => void;
  onRestore: (locator: ReaderCheckpoint) => void;
}

const button =
  'min-h-11 rounded-md border border-current/25 px-3 py-2 text-sm hover:bg-sky-500/10 focus-visible:outline-2 focus-visible:outline-sky-500';

export function ReaderLookup({
  mode,
  adapter,
  progress,
  estimated,
  onClose,
  onPreview,
  onRestore,
}: ReaderLookupProps) {
  const nl = useLanguage().language === 'nl';
  const text = (dutch: string, english: string) => (nl ? dutch : english);
  const dialog = useRef<HTMLDialogElement>(null);
  const queryInput = useRef<HTMLInputElement>(null);
  const controller = useRef<AbortController | null>(null);
  const [query, setQuery] = useState('');
  const [hits, setHits] = useState<ReaderSearchHit[]>([]);
  const [status, setStatus] = useState<'ready' | 'searching' | 'done' | 'error' | 'truncated'>(
    'ready',
  );
  const label =
    mode === 'search'
      ? text('Zoek in boek', 'Search book')
      : text('Leesplekken', 'Reading history');
  const history =
    progress?.previousPositions?.filter((item) => item.value !== progress.value) ?? [];
  useMountEffect(() => {
    const panel = dialog.current;
    if (panel?.showModal) panel.showModal();
    else panel?.setAttribute('open', '');
    queryInput.current?.focus();
    return () => {
      controller.current?.abort();
      panel?.close?.();
    };
  });

  const search = async () => {
    if (!adapter.search || !query.trim()) return;
    controller.current?.abort();
    const run = new AbortController();
    controller.current = run;
    setHits([]);
    setStatus('searching');
    try {
      const truncated = await adapter.search(query.trim(), run.signal, (items) => {
        if (!run.signal.aborted) setHits((previous) => [...previous, ...items]);
      });
      if (!run.signal.aborted) setStatus(truncated ? 'truncated' : 'done');
    } catch {
      if (!run.signal.aborted) setStatus('error');
    }
  };

  const describe = (source?: string, date?: string) =>
    [
      source === 'kobo' ? 'Kobo' : text('Webreader', 'Web reader'),
      date
        ? new Date(date).toLocaleString(nl ? 'nl-NL' : 'en-GB', {
            dateStyle: 'medium',
            timeStyle: 'short',
          })
        : null,
    ]
      .filter(Boolean)
      .join(' · ');
  return (
    <dialog
      ref={dialog}
      onCancel={onClose}
      aria-label={label}
      className="m-auto max-h-[85dvh] w-[min(34rem,94vw)] rounded-xl bg-white p-4 text-slate-950 shadow-xl backdrop:bg-black/50 dark:bg-slate-900 dark:text-slate-100"
    >
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">{label}</h2>
        <button type="button" className={button} onClick={onClose}>
          {nl ? 'Sluiten' : 'Close'}
        </button>
      </div>
      {mode === 'history' ? (
        <>
          <p className="mb-3 text-sm">
            {describe(progress?.source, progress?.updatedAt)} ·{' '}
            {estimated
              ? text('Geschatte plaats', 'Estimated position')
              : text('Opgeslagen plaats', 'Saved position')}
          </p>
          <p className="mb-2 font-medium">
            {nl ? 'Vorige leesplek herstellen' : 'Restore previous position'}
          </p>
          {history.length === 0 && (
            <p className="text-sm">
              {nl
                ? 'Nog geen andere plekken in deze uitgave.'
                : 'No other positions for this edition yet.'}
            </p>
          )}
          <ul className="space-y-2">
            {history.map((item) => (
              <li key={item.value}>
                <button
                  type="button"
                  className={button + ' w-full text-left'}
                  onClick={() => onRestore(item)}
                >
                  <strong>{Math.round(item.progression * 100)}%</strong> ·{' '}
                  {describe(item.source, item.updatedAt)}
                </button>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <>
          <form
            className="flex gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              void search();
            }}
          >
            <input
              ref={queryInput}
              type="search"
              aria-label={nl ? 'Zoekterm' : 'Search term'}
              placeholder={nl ? 'Woord of zin' : 'Word or phrase'}
              value={query}
              maxLength={100}
              onChange={(event) => setQuery(event.currentTarget.value)}
              className="min-w-0 flex-1 rounded-md border border-current/30 px-2"
            />
            <button type="submit" className={button} disabled={!query.trim()}>
              {nl ? 'Zoeken' : 'Search'}
            </button>
          </form>
          <div role="status" className="my-3 text-sm">
            {status === 'ready' &&
              (nl
                ? 'Ook offline. Je zoekterm blijft op dit apparaat.'
                : 'Works offline. Your search stays on this device.')}
            {status === 'searching' && (nl ? 'Zoeken…' : 'Searching…')}
            {status === 'done' &&
              (hits.length
                ? `${hits.length} ${nl ? 'gevonden' : 'found'}`
                : text('Niets gevonden.', 'No results.'))}
            {status === 'error' && (nl ? 'Zoeken is onderbroken.' : 'Search interrupted.')}
            {status === 'truncated' &&
              (nl
                ? 'Eerste 250 resultaten. Verfijn je zoekterm.'
                : 'First 250 results. Refine your search.')}
          </div>
          <ul className="space-y-2">
            {hits.map((hit) => (
              <li key={hit.cfi}>
                <button
                  type="button"
                  className={button + ' w-full text-left wrap-anywhere'}
                  onClick={() => onPreview(hit.cfi)}
                >
                  {hit.section && <strong className="mb-1 block">{hit.section}</strong>}
                  {hit.excerpt.pre}
                  <mark>{hit.excerpt.match}</mark>
                  {hit.excerpt.post}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </dialog>
  );
}
