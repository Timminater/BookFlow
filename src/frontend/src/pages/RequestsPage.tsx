import { useCallback, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import { ManualEpubUpload } from '../components/ManualEpubUpload';
import { useLanguage } from '../contexts/LanguageContext';
import { useDependencyEffect } from '../hooks/useMountEffect';
import { v1Api } from '../services/v1Api';
import type { V1AdminRequest, V1RequestProcess, V1UserRequest } from '../types/v1';
import { createIdempotencyKey } from '../utils/idempotencyKey';
import { InteractiveSearchModal } from './InteractiveSearchModal';
import {
  canManageRequestProcess,
  requestStatusLabel,
  requesterName,
  requesterSummary,
} from './requestsPresentation';
import { SearchIssues } from './SearchIssues';

interface RequestsPageProps {
  isAdmin: boolean;
  onShowToast: (message: string, type: 'success' | 'error' | 'info') => void;
}

const terminal = new Set(['fulfilled', 'rejected', 'cancelled']);
const errorMessage = (caught: unknown): string =>
  caught instanceof Error ? caught.message : 'The action could not be completed.';

/** Book-centric request list. Admin actions operate on the shared request process. */
export const RequestsPage = ({ isAdmin, onShowToast }: RequestsPageProps) => {
  const { t } = useLanguage();
  const statusLabel = (state: string) => requestStatusLabel(state, t);
  const [searchParams] = useSearchParams();
  const requestIdValue = Number(searchParams.get('requestId'));
  const requestedRequestId =
    Number.isSafeInteger(requestIdValue) && requestIdValue > 0 ? requestIdValue : null;
  const [requests, setRequests] = useState<Array<V1AdminRequest | V1UserRequest>>([]);
  const [requestProcesses, setRequestProcesses] = useState<V1RequestProcess[]>([]);
  const [history, setHistory] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const requestElements = useRef(new Map<number, HTMLElement>());
  const focusedRequestId = useRef<number | null>(null);
  const [interactiveSearch, setInteractiveSearch] = useState<{
    requestProcess: V1RequestProcess;
    title: string;
    author?: string | null;
    profile?: string | null;
  } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [requestPage, requestProcessPage] = await Promise.all([
        isAdmin ? v1Api.adminRequests(undefined, 0, 200) : v1Api.userRequests(0, 200),
        isAdmin
          ? v1Api.requestProcesses(0, 200)
          : Promise.resolve({ items: [] as V1RequestProcess[] }),
      ]);
      setRequests(requestPage.items);
      setRequestProcesses(requestProcessPage.items);
      setError(null);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setLoading(false);
    }
  }, [isAdmin]);
  useDependencyEffect(() => {
    void load();
  }, [load]);
  useDependencyEffect(() => {
    if (loading || requestedRequestId === null) return;
    const target = requests.find((item) => item.id === requestedRequestId);
    if (!target) {
      if (focusedRequestId.current !== requestedRequestId) {
        focusedRequestId.current = requestedRequestId;
        onShowToast(t('requestList.notFound', { id: requestedRequestId }), 'error');
      }
      return;
    }
    const showHistory = terminal.has(target.status);
    if (history !== showHistory) {
      setHistory(showHistory);
      return;
    }
    if (focusedRequestId.current === requestedRequestId) return;
    const element = requestElements.current.get(requestedRequestId);
    if (!element) return;
    focusedRequestId.current = requestedRequestId;
    element.focus({ preventScroll: true });
    element.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }, [history, loading, onShowToast, requestedRequestId, requests]);

  const action = async (operation: () => Promise<unknown>, success: string) => {
    try {
      await operation();
      onShowToast(success, 'success');
      await load();
    } catch (caught) {
      setError(errorMessage(caught));
    }
  };
  const rejectRequest = (requestId: number) => {
    // oxlint-disable-next-line no-alert -- optional reviewer notes belong on the rejection audit.
    const note = window.prompt(t('requestList.rejectReason'));
    if (note === null) return;
    void action(() => v1Api.rejectRequest(requestId, note || undefined), t('requestList.rejected'));
  };

  const visible = requests.filter((request) =>
    history ? terminal.has(request.status) : !terminal.has(request.status),
  );
  const groups = new Map<number, Array<V1AdminRequest | V1UserRequest>>();
  for (const request of visible)
    groups.set(request.book_id, [...(groups.get(request.book_id) ?? []), request]);

  return (
    <section className="pb-16">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold text-(--text)">{t('activity.requests')}</h1>
          <p className="mt-2 text-sm opacity-65">
            {isAdmin ? t('requestList.adminIntro') : t('requestList.readerIntro')}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            className="rounded-md border border-(--border-muted) px-3 py-2 text-sm aria-pressed:bg-(--hover-surface) aria-pressed:font-semibold"
            aria-pressed={!history}
            onClick={() => setHistory(false)}
          >
            {t('requestList.active')}
          </button>
          <button
            type="button"
            className="rounded-md border border-(--border-muted) px-3 py-2 text-sm aria-pressed:bg-(--hover-surface) aria-pressed:font-semibold"
            aria-pressed={history}
            onClick={() => setHistory(true)}
          >
            {t('requestList.history')}
          </button>
          <button
            type="button"
            className="rounded-md border border-(--border-muted) px-3 py-2 text-sm aria-pressed:bg-(--hover-surface) aria-pressed:font-semibold"
            onClick={() => void load()}
          >
            {t('requestList.refresh')}
          </button>
        </div>
      </div>
      {error && (
        <p className="mt-5 rounded-md border border-red-400/35 bg-red-500/10 p-3 text-sm text-red-700 dark:text-red-200">
          {error}
        </p>
      )}
      {loading ? (
        <p className="mt-8 text-sm opacity-65">{t('common.loading')}</p>
      ) : (
        [...groups.entries()].map(([bookId, group]) => {
          const first = group[0];
          const processId = group.find((item) => item.request_process_id)?.request_process_id;
          const requestProcess = requestProcesses.find((item) => item.id === processId);
          const title = 'book_title' in first ? first.book_title : first.title;
          const requesterNames = isAdmin
            ? group.map((request) => ('requester_name' in request ? request.requester_name : null))
            : [];
          return (
            <article
              key={bookId}
              ref={(element) => {
                for (const item of group) {
                  if (element) requestElements.current.set(item.id, element);
                  else requestElements.current.delete(item.id);
                }
              }}
              tabIndex={-1}
              className={`mt-5 rounded-xl border p-4 wrap-anywhere outline-none ${
                requestedRequestId !== null && group.some((item) => item.id === requestedRequestId)
                  ? 'border-violet-500 ring-2 ring-violet-500/35'
                  : 'border-(--border-muted)'
              }`}
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="font-semibold">
                    <Link
                      to={`/catalog/${bookId}`}
                      className="transition hover:text-violet-600 hover:underline dark:hover:text-violet-300"
                    >
                      {title || t('requestList.bookId', { id: bookId })}
                    </Link>
                  </h2>
                  {'book_author' in first && first.book_author && (
                    <p className="text-sm opacity-65">{first.book_author}</p>
                  )}
                  <p className="mt-1 text-xs opacity-60">
                    {isAdmin
                      ? requesterSummary(requesterNames, {
                          requestedBy: t('requests.requestedBy'),
                          requestedByCount: t('requests.requestedByCount'),
                          unknownRequester: t('requests.unknownRequester'),
                        })
                      : t('requestList.myRequest')}{' '}
                    · {t('requestList.profile')}{' '}
                    {first.profile_name ?? t('catalogDetail.requestDefault')}
                  </p>
                </div>
                <span className="rounded-full bg-(--bg-soft) px-3 py-1 text-xs font-medium">
                  {statusLabel(requestProcess?.status ?? first.status)}
                </span>
              </div>
              {!history && (
                <SearchIssues
                  code={
                    requestProcess?.error_code ??
                    ('search_error' in first ? first.search_error : null)
                  }
                  errors={
                    requestProcess &&
                    ['waiting_for_release', 'needs_attention'].includes(requestProcess.status)
                      ? requestProcess.search_errors_json
                      : null
                  }
                />
              )}
              <div className="mt-4 flex flex-wrap gap-2">
                {!isAdmin &&
                  (first.status === 'pending_approval' || first.status === 'approved') && (
                    <button
                      type="button"
                      className="rounded border border-red-500/40 px-3 py-1.5 text-xs text-red-800 focus-visible:outline-2 focus-visible:outline-offset-2 dark:text-red-200"
                      onClick={() =>
                        void action(
                          () => v1Api.cancelRequest(first.id, createIdempotencyKey()),
                          t('bookDetail.requestCancelled'),
                        )
                      }
                    >
                      {t('requestList.cancel')}
                    </button>
                  )}
                {isAdmin && first.status === 'pending_approval' && (
                  <>
                    <button
                      type="button"
                      className="rounded bg-violet-600 px-3 py-1.5 text-xs font-medium text-white"
                      onClick={() =>
                        void action(() => v1Api.approveRequest(first.id), t('requestList.approved'))
                      }
                    >
                      {t('requestList.approve')}
                    </button>
                    <button
                      type="button"
                      className="rounded border border-red-500/40 px-3 py-1.5 text-xs text-red-800 focus-visible:outline-2 focus-visible:outline-offset-2 dark:text-red-200"
                      onClick={() => rejectRequest(first.id)}
                    >
                      {t('requestList.reject')}
                    </button>
                  </>
                )}
                {isAdmin && (
                  <ManualEpubUpload
                    bookId={bookId}
                    onUploaded={async () => {
                      onShowToast(t('manualUpload.complete'), 'success');
                      await load();
                    }}
                    onError={(message) => {
                      setError(message);
                      onShowToast(message, 'error');
                    }}
                  />
                )}
                {isAdmin &&
                  requestProcess &&
                  canManageRequestProcess(history, requestProcess.status) && (
                    <>
                      <button
                        type="button"
                        disabled={
                          !['queued', 'waiting_for_release', 'needs_attention'].includes(
                            requestProcess.status,
                          )
                        }
                        className="rounded border border-(--border-muted) px-3 py-1.5 text-xs disabled:opacity-50"
                        onClick={() =>
                          void action(
                            () => v1Api.searchNow(requestProcess.id),
                            t('requests.scheduled'),
                          )
                        }
                      >
                        {t('requests.auto')}
                      </button>
                      <button
                        type="button"
                        disabled={['downloading', 'importing'].includes(requestProcess.status)}
                        className="rounded border border-(--border-muted) px-3 py-1.5 text-xs disabled:opacity-50"
                        onClick={() =>
                          setInteractiveSearch({
                            requestProcess,
                            title: title || t('requestList.bookId', { id: bookId }),
                            author: 'book_author' in first ? first.book_author : null,
                            profile: first.profile_name,
                          })
                        }
                      >
                        {t('interactiveSearch.title')}
                      </button>
                      <button
                        type="button"
                        className="rounded border border-red-500/40 px-3 py-1.5 text-xs text-red-700 dark:text-red-300"
                        onClick={() => {
                          // oxlint-disable-next-line no-alert -- cancelling affects every requester in this process.
                          if (!window.confirm(t('requests.confirmCancel'))) return;
                          void action(
                            () => v1Api.cancelRequestProcess(requestProcess.id),
                            t('bookDetail.requestCancelled'),
                          );
                        }}
                      >
                        {t('requests.cancelProcess')}
                      </button>
                    </>
                  )}
              </div>
              {isAdmin && (
                <ul
                  aria-label={t('requests.requesterList')}
                  className="mt-4 border-t border-(--border-muted) pt-3 text-xs opacity-70"
                >
                  {group.map((request) => (
                    <li key={request.id}>
                      #{request.id}{' '}
                      {requesterName(
                        'requester_name' in request ? request.requester_name : null,
                        t('requests.unknownRequester'),
                      )}{' '}
                      · {statusLabel(request.status)} ·{' '}
                      {request.profile_name ?? t('catalogDetail.requestDefault')}
                    </li>
                  ))}
                </ul>
              )}
            </article>
          );
        })
      )}
      {!loading && groups.size === 0 && (
        <p className="mt-6 rounded-xl border border-dashed border-(--border-muted) p-8 text-sm opacity-65">
          {t(history ? 'requestList.noHistory' : 'requestList.noActive')}
        </p>
      )}
      {interactiveSearch && (
        <InteractiveSearchModal
          requestProcess={interactiveSearch.requestProcess}
          title={interactiveSearch.title}
          author={interactiveSearch.author}
          profile={interactiveSearch.profile}
          onClose={() => {
            setInteractiveSearch(null);
            void load();
          }}
          onShowToast={onShowToast}
          onChanged={load}
        />
      )}
    </section>
  );
};
