import { useCallback, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';

import { useLanguage } from '../contexts/LanguageContext';
import { useNetworkStatus } from '../contexts/NetworkStatusContext';
import { useDependencyEffect } from '../hooks/useMountEffect';
import {
  offlineReadingLibrary,
  offlineReadingStore,
  protectOfflineReaderFile,
  sendPendingProgress,
  syncOfflineProgress,
} from '../library/offline';
import { v1Api } from '../services/v1Api';
import { readerAdapterFactory } from './adapters/readerAdapterFactory';
import { BrowserReader } from './components/BrowserReader';
import { bookFileFromBlob, downloadBookFile, fetchBookFile } from './fileActions';
import { canReadInBrowser } from './formatCapabilities';
import { getReaderProgress, readerFileFromV1, readerLocatorForOpen } from './readerApi';
import { loadReaderLocator, saveReaderLocator } from './readerLocatorStore';
import type { ReaderFile, ReaderLocator, ReaderProgress } from './types';

const positiveId = (value: string | undefined): number | null => {
  const id = Number(value);
  return Number.isInteger(id) && id > 0 ? id : null;
};

/**
 * Route-level orchestration is intentionally separate from App.tsx so the
 * reader can be wired into the route table after both engine dependencies are
 * added. It only needs V1BookFile IDs and the existing V1 progress endpoints.
 */
interface ReaderPageProps {
  accountId: string;
}

interface ReaderOpenState {
  file: ReaderFile;
  /** `null` is a completed decision: it means no previous locator exists. */
  initialLocator: ReaderLocator | null;
  serverProgress?: ReaderProgress | null;
}

export const ReaderPage = ({ accountId }: ReaderPageProps) => {
  const nl = useLanguage().language === 'nl';
  const offlineError = nl
    ? 'Dit boek is offline niet beschikbaar.'
    : 'The book could not be loaded offline.';
  const { bookId: rawBookId, fileId: rawFileId } = useParams();
  const navigate = useNavigate();
  const { isOnline } = useNetworkStatus();
  const [openState, setOpenState] = useState<ReaderOpenState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pendingWrite = useRef<Promise<unknown> | null>(null);
  const timer = useRef<number | null>(null);

  const bookId = positiveId(rawBookId);
  const fileId = positiveId(rawFileId);
  const file = openState?.file ?? null;

  const flushProgress = useCallback(async () => {
    const write = pendingWrite.current;
    if (!write) return;
    pendingWrite.current = null;
    await write;
    if (isOnline) {
      await syncOfflineProgress(offlineReadingStore, accountId, sendPendingProgress).catch(
        () => undefined,
      );
    }
  }, [accountId, isOnline]);

  useDependencyEffect(() => {
    if (!bookId || !fileId) {
      setError(nl ? 'Ongeldige boeklink.' : 'The book or file link is invalid.');
      return undefined;
    }
    let cancelled = false;
    setError(null);
    setOpenState(null);
    const releaseOfflineProtection = protectOfflineReaderFile(fileId);
    const openCached = async () => {
      const cached = await offlineReadingLibrary.getBook(accountId, fileId).catch(() => null);
      if (!cached || cancelled || cached.bookId !== bookId) return false;
      setOpenState({
        file: {
          bookId: cached.bookId,
          fileId: cached.fileId,
          title: cached.title,
          author: cached.author,
          format: cached.format,
          contentUrl: cached.contentUrl,
          content: cached.content,
          etag: cached.etag,
        },
        initialLocator: readerLocatorForOpen(loadReaderLocator(accountId, bookId, fileId), {
          value: cached.progress.locator,
          progression: cached.progress.progression,
          updatedAt: cached.progress.lastReadAt,
          completed: cached.progress.completed,
        }),
      });
      return true;
    };

    if (!isOnline) {
      void openCached().then((opened) => {
        if (!cancelled && !opened) setError(offlineError);
      });
    } else {
      void Promise.all([v1Api.book(bookId), getReaderProgress(bookId, fileId)]).then(
        async ([detail, serverProgress]) => {
          if (cancelled) return;
          const selected = detail.files.find((entry) => entry.id === fileId);
          if (!selected) {
            setError(
              nl
                ? 'Dit bestand is niet meer beschikbaar in je bibliotheek.'
                : 'This file is no longer available in your library.',
            );
            return;
          }
          if (!canReadInBrowser(selected.file_format)) {
            setError(
              nl
                ? 'Dit formaat wordt niet ondersteund door de webreader.'
                : `${selected.file_format.toUpperCase()} is not supported by the browser reader.`,
            );
            return;
          }
          const readerFile = readerFileFromV1({
            bookId,
            fileId,
            title: detail.book.title,
            author: detail.book.author,
            format: selected.file_format,
          });
          setOpenState({
            file: readerFile,
            initialLocator: readerLocatorForOpen(
              loadReaderLocator(accountId, bookId, fileId),
              serverProgress,
            ),
            serverProgress,
          });
          const cached = await offlineReadingLibrary.getBook(accountId, fileId).catch(() => null);
          if (cancelled) return;
          const progress = serverProgress
            ? {
                locator: serverProgress.value,
                progression: serverProgress.progression,
                completed: serverProgress.completed,
                lastReadAt: serverProgress.updatedAt ?? new Date().toISOString(),
              }
            : undefined;
          const metadata = {
            accountId,
            bookId,
            fileId,
            title: detail.book.title,
            author: detail.book.author,
            format: selected.file_format,
            coverUrl: detail.book.cover_url,
            contentUrl: readerFile.contentUrl,
            progress,
          };
          void (
            cached
              ? offlineReadingLibrary.refreshBook(accountId, fileId)
              : offlineReadingLibrary.downloadAndCache(metadata, new Set([fileId]))
          ).catch(() => undefined);
        },
        async (caught: unknown) => {
          if (cancelled) return;
          if (
            caught &&
            typeof caught === 'object' &&
            'status' in caught &&
            [401, 403, 404].includes(Number(caught.status))
          ) {
            setError(
              nl
                ? 'Dit bestand is niet meer beschikbaar in je bibliotheek.'
                : 'This file is no longer available in your library.',
            );
            await offlineReadingStore.deleteBook(accountId, fileId).catch(() => undefined);
            return;
          }
          if (!(await openCached()) && !cancelled) setError(offlineError);
        },
      );
    }
    return () => {
      cancelled = true;
      releaseOfflineProtection();
    };
  }, [accountId, bookId, fileId]);

  useDependencyEffect(
    () => () => {
      if (timer.current !== null) window.clearTimeout(timer.current);
      void flushProgress();
    },
    [flushProgress, bookId, fileId],
  );

  const scheduleProgress = useCallback(
    (locator: ReaderLocator) => {
      if (!bookId || !fileId) return;
      const updatedAt = new Date().toISOString();
      saveReaderLocator(accountId, bookId, fileId, { ...locator, updatedAt });
      // Persist immediately. Only the network request is debounced.
      pendingWrite.current = offlineReadingLibrary
        .recordProgress(
          accountId,
          bookId,
          fileId,
          {
            locator: locator.value,
            progression: locator.progression,
            completed: locator.progression === 1,
            lastReadAt: updatedAt,
          },
          new Set([fileId]),
        )
        .catch(() => {
          if (!isOnline) return undefined;
          return v1Api
            .setReadingProgress(bookId, locator.progression, false, {
              accountId,
              fileId,
              locator: { value: locator.value, progression: locator.progression },
              clientUpdatedAt: updatedAt,
              completed: locator.progression === 1,
            })
            .catch(() => undefined);
        });
      if (timer.current !== null) window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => {
        timer.current = null;
        void flushProgress();
      }, 1500);
    },
    [accountId, bookId, fileId, isOnline, flushProgress],
  );

  const loadActionFile = useCallback(async (): Promise<File> => {
    if (!bookId || !fileId || !file) throw new Error('Het boekbestand is niet beschikbaar.');
    const cached = await offlineReadingLibrary.getBook(accountId, fileId);
    if (cached) {
      return bookFileFromBlob(cached.content, file.title, file.format, cached.contentType);
    }
    return fetchBookFile(v1Api.libraryFileDownloadUrl(bookId, fileId), file.title, file.format);
  }, [accountId, bookId, file, fileId]);

  if (error) {
    return (
      <div className="p-8">
        <p className="text-sm">{error}</p>
        <button
          type="button"
          className="mt-3 rounded bg-sky-700 px-3 py-2 text-sm text-white"
          onClick={() => {
            void navigate(isOnline ? '/library' : '/');
          }}
        >
          {nl ? 'Terug naar bibliotheek' : 'Back to library'}
        </button>
      </div>
    );
  }

  if (!file)
    return <p className="p-8 text-sm opacity-70">{nl ? 'Boek openen…' : 'Opening book…'}</p>;

  return (
    <BrowserReader
      key={file.fileId}
      file={file}
      serverProgress={openState?.serverProgress}
      initialLocator={openState?.initialLocator}
      adapterFactory={readerAdapterFactory}
      onBack={() => {
        void navigate(isOnline ? `/library/${file.bookId}` : '/');
      }}
      onProgressChange={scheduleProgress}
      onDownload={async () => downloadBookFile(await loadActionFile())}
    />
  );
};
