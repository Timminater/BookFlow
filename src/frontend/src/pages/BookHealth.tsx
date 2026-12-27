import { useState } from 'react';
import { Link } from 'react-router-dom';

import { useLanguage } from '../contexts/LanguageContext';
import { useDependencyEffect } from '../hooks/useMountEffect';
import { requestV1 } from '../services/v1Api';

type Inspection = { result: string | null; detail: string | null };
type Health = {
  push_configured: boolean;
  files: (Inspection & {
    id: number;
    book_id: number;
    title: string;
    author: string;
    file_format: string;
    checked_at: string | null;
    feedback: string | null;
  })[];
  attempts: {
    id: number;
    process_id: number;
    title: string;
    client_type: string | null;
    updated_at: string;
    client_reference: boolean;
    imported: boolean;
    recipients: number;
  }[];
};
type Inbox = Inspection & {
  name: string;
  title?: string;
  author?: string;
  language?: string;
  digest?: string;
  duplicate?: number;
  matches: {
    id: number;
    title: string;
    author: string;
    language: string;
    requests: number;
    has_file: boolean;
  }[];
};
type Storage = {
  present: number;
  missing: number;
  archive_bytes: number;
  verified_at: string | null;
  uncompressed: Record<string, number>;
  free_bytes: number;
};
const btn =
  'min-h-10 rounded-lg border border-(--border-muted) px-3 py-2 hover:bg-(--hover-surface) disabled:opacity-60';
const mb = (bytes: number) => (bytes / 1048576).toFixed(1) + ' MiB';
const post = (path: string, data: object) =>
  requestV1(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });

export function StorageOverview({ revision }: { revision: string }) {
  const { t } = useLanguage();
  const [space, setSpace] = useState<Storage | null>(null);
  const [failed, setFailed] = useState(false);
  useDependencyEffect(() => {
    let live = true;
    void requestV1<Storage>('/admin/backups/storage')
      .then((s) => {
        if (live) {
          setSpace(s);
          setFailed(false);
        }
      })
      .catch(() => {
        if (live) setFailed(true);
      });
    return () => {
      live = false;
    };
  }, [revision]);
  if (failed) return <p role="status">{t('bookHealth.storageInformationUnavailable')}</p>;
  if (!space) return null;
  const names: Record<string, string> = {
    database: 'Database',
    covers: t('bookHealth.covers'),
    patcher: 'Kobo-patcher',
    other: t('bookHealth.other'),
  };
  return (
    <div className="my-4 space-y-2 rounded-xl bg-(--bg-soft) p-4 text-sm">
      <p className="font-semibold">
        {t('bookHealth.archivesPresent')} · {space.present} · {mb(space.archive_bytes)}
      </p>
      <p>
        {t('bookHealth.lastVerified')} ·{' '}
        {space.verified_at ? new Date(space.verified_at).toLocaleString() : '—'}
      </p>
      {space.missing > 0 && (
        <p className="font-medium text-amber-900 dark:text-amber-200">
          {space.missing} {t('bookHealth.recordsWithoutAnArchiveExcludedFrom')}
        </p>
      )}
      <details>
        <summary className="cursor-pointer">
          {t('bookHealth.beforeCompression')} ·{' '}
          {mb(Object.values(space.uncompressed).reduce((a, b) => a + b, 0))} ·{' '}
          {mb(space.free_bytes)} {t('bookHealth.free')}
        </summary>
        <ul className="mt-2">
          {Object.entries(space.uncompressed).map(([key, value]) => (
            <li key={key}>
              {names[key]} · {mb(value)}
            </li>
          ))}
        </ul>
        <p className="pt-2">{t('bookHealth.backUpBookFilesSeparatelyThey')}</p>
      </details>
    </div>
  );
}

export function BookHealth() {
  const { t } = useLanguage();
  const [data, setData] = useState<Health | null>(null);
  const [inbox, setInbox] = useState<Inbox[] | null>(null);
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const labels: Record<string, string> = {
    ok: t('bookHealth.ok'),
    warning: t('bookHealth.warning'),
    invalid: t('bookHealth.invalid'),
    package: t('bookHealth.packageChecked'),
    spine: t('bookHealth.missingReadingOrder'),
    metadata: t('bookHealth.checkMetadata'),
    container: t('bookHealth.invalidEpubContainer'),
    chapter: t('bookHealth.missingChapter'),
    unavailable: t('bookHealth.fileUnavailable'),
    changed: t('bookHealth.fileChanged'),
    kobo: t('bookHealth.koboProblem'),
    open: t('bookHealth.cannotOpen'),
  };
  const label = (item: Inspection) =>
    item.result
      ? [labels[item.result], labels[item.detail ?? '']].filter(Boolean).join(' · ')
      : t('bookHealth.notChecked');
  const load = async (q: string) =>
    setData(await requestV1<Health>('/admin/inspections?q=' + encodeURIComponent(q)));
  const scan = async (start: number) => {
    const response = await requestV1<{ items: Inbox[] }>('/admin/inbox?offset=' + start);
    setInbox(response.items);
    setOffset(start);
  };
  const run = async (action: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    setMessage('');
    try {
      await action();
    } catch {
      setMessage(t('bookHealth.failedRefreshAndCheckTheFile'));
    } finally {
      setBusy(false);
    }
  };
  useDependencyEffect(() => {
    void run(() => load(''));
  }, []);
  const inspect = (id: number, resolve = false) =>
    run(async () => {
      await post('/admin/inspections/' + id, { resolve });
      await load(query);
      setMessage(resolve ? t('bookHealth.reportResolved') : t('bookHealth.fileChecked'));
    });
  const approve = (item: Inbox, id: number) =>
    run(async () => {
      await post('/admin/catalog/books/' + id + '/files', { name: item.name, digest: item.digest });
      setMessage(t('bookHealth.imported') + item.name);
      await Promise.all([scan(offset), load(query)]);
    });
  const yes = (flag: boolean) => (flag ? t('bookHealth.yes') : t('bookHealth.no'));
  return (
    <section className="mb-6 space-y-4 rounded-xl border border-(--border-muted) p-4 text-sm sm:p-5">
      <h2 className="text-base font-semibold">{t('bookHealth.filesAndReports')}</h2>
      {data && !data.push_configured && <p>{t('bookHealth.webPushIsOffCheckVapid')}</p>}
      {message && (
        <p role="status" className="font-medium wrap-anywhere">
          {message}
        </p>
      )}
      {!!data?.attempts.length && (
        <div className="space-y-2">
          <h3 className="font-semibold">{t('bookHealth.downloadsUnchangedFor24Hours')}</h3>
          {data.attempts.map((a) => (
            <div key={a.id}>
              <strong>{a.title}</strong> · {a.updated_at} · {a.client_type || '—'} ·{' '}
              {t('bookHealth.clientIdKnown')} {yes(a.client_reference)} ·{' '}
              {t('bookHealth.recipients')} {a.recipients} · {t('bookHealth.importedLabel')}{' '}
              {yes(a.imported)}
            </div>
          ))}
          <Link to="/admin/request-processes" className="underline">
            {t('bookHealth.reviewRequests')}
          </Link>
        </div>
      )}
      <details>
        <summary className="min-h-10 cursor-pointer font-semibold">
          {t('bookHealth.epubChecksAndReports')} ·{' '}
          {data?.files.filter((f) => f.feedback).length ?? 0} {t('bookHealth.reportedInSelection')}
        </summary>
        <form
          className="mb-2 flex flex-wrap gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            void run(() => load(query));
          }}
        >
          <input
            className={btn + ' min-w-0 flex-1'}
            aria-label={t('bookHealth.titleOrBookId')}
            placeholder={t('bookHealth.titleOrBookId')}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          <button type="submit" className={btn} disabled={busy}>
            {t('bookHealth.search')}
          </button>
        </form>
        <p>{t('bookHealth.upTo50FilesPerSearch')}</p>
        <ul className="max-h-96 divide-y divide-(--border-muted) overflow-y-auto">
          {data?.files.map((f) => (
            <li key={f.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
              <div className="min-w-0 wrap-anywhere">
                <Link className="font-semibold underline" to={'/catalog/' + f.book_id}>
                  {f.title}
                </Link>{' '}
                · {f.author} · {f.file_format.toUpperCase()}
                {f.feedback && (
                  <p className="font-semibold text-amber-900 dark:text-amber-200">
                    {f.feedback
                      .split(',')
                      .map((r) => labels[r])
                      .join(' · ')}
                  </p>
                )}
                <p>
                  {label(f)} {f.checked_at && ' · ' + f.checked_at + ' UTC'}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                {['epub', 'kepub'].includes(f.file_format) && (
                  <button
                    type="button"
                    className={btn}
                    disabled={busy}
                    onClick={() => void inspect(f.id)}
                  >
                    {t('bookHealth.recheck')}
                  </button>
                )}
                {f.feedback && (
                  <button
                    type="button"
                    className={btn}
                    disabled={busy}
                    onClick={() => void inspect(f.id, true)}
                  >
                    {t('bookHealth.resolveReports')}
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      </details>
      <details>
        <summary className="min-h-10 cursor-pointer font-semibold">
          {t('bookHealth.reviewImportFolder')}
        </summary>
        <p className="mb-3">{t('bookHealth.putEpubsInTheInboxFolder')}</p>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            className={btn}
            disabled={busy}
            onClick={() => void run(() => scan(0))}
          >
            {t('bookHealth.scanFolder')}
          </button>
          {offset > 0 && (
            <button
              type="button"
              className={btn}
              disabled={busy}
              onClick={() => void run(() => scan(offset - 20))}
            >
              {t('bookHealth.previous')}
            </button>
          )}
          {inbox?.length === 20 && (
            <button
              type="button"
              className={btn}
              disabled={busy}
              onClick={() => void run(() => scan(offset + 20))}
            >
              {t('bookHealth.next')}
            </button>
          )}
        </div>
        {busy && <p role="status">{t('bookHealth.working')}</p>}
        {inbox?.length === 0 && <p>{t('bookHealth.noEpubFilesFound')}</p>}
        {inbox?.map((item) => (
          <div
            key={item.name}
            className="mt-3 space-y-2 border-t border-(--border-muted) pt-3 wrap-anywhere"
          >
            <strong>{item.name}</strong>
            <p>
              {[item.title, item.author, item.language, label(item)].filter(Boolean).join(' · ')}
            </p>
            {item.duplicate ? (
              <p>
                {t('bookHealth.identicalToBook')} #{item.duplicate}
              </p>
            ) : (
              item.result !== 'invalid' &&
              (item.matches.length ? (
                item.matches.map((b) => (
                  <form
                    key={b.id}
                    className="grid gap-2"
                    onSubmit={(event) => {
                      event.preventDefault();
                      void approve(item, b.id);
                    }}
                  >
                    <label className="flex items-start gap-2">
                      <input type="checkbox" required className="mt-1 shrink-0" />
                      <span>
                        #{b.id} · {b.title} · {b.author} · {b.language} · {b.requests}{' '}
                        {t('bookHealth.requests')}{' '}
                        {b.has_file ? t('bookHealth.alreadyHasAFile') : ''}
                      </span>
                    </label>
                    <button type="submit" className={btn + ' justify-self-start'} disabled={busy}>
                      {t('bookHealth.approveAndImport')}
                    </button>
                  </form>
                ))
              ) : (
                <p>{t('bookHealth.noMatchingTitleUseManualUpload')}</p>
              ))
            )}
          </div>
        ))}
      </details>
    </section>
  );
}
