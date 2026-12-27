/*
 * IndexedDB's DOM declarations return `any` for persisted records. This is the
 * one containment boundary: every value stored here is written by this module.
 */
/* oxlint-disable typescript/no-unsafe-assignment, typescript/no-unsafe-type-assertion, typescript/no-unnecessary-type-assertion, typescript/no-unnecessary-type-parameters */
import { getBasePath } from '../../utils/basePath';
import type { OfflineBook, PendingProgress, ReadingProgress } from './types';

export interface OfflineReadingStore {
  getBook(accountId: string, fileId: number): Promise<OfflineBook | null>;
  listBooks(accountId: string): Promise<OfflineBook[]>;
  putBook(book: OfflineBook): Promise<void>;
  deleteBook(accountId: string, fileId: number): Promise<void>;
  getPendingProgress(accountId: string, fileId: number): Promise<PendingProgress | null>;
  listPendingProgress(accountId: string): Promise<PendingProgress[]>;
  putPendingProgress(progress: PendingProgress): Promise<void>;
  deletePendingProgress(accountId: string, fileId: number): Promise<void>;
  acknowledge(action: PendingProgress, server: ReadingProgress | null): Promise<void>;
  clearAccount(accountId: string): Promise<void>;
}

export const OFFLINE_READER_DATABASE_NAME = `bookflow-offline-reader:${encodeURIComponent(getBasePath())}`;

interface Records {
  book?: OfflineBook;
  pending?: PendingProgress;
}

type Mutation = (current: Records) => {
  book?: OfflineBook | null;
  pending?: PendingProgress | null;
};

const newer = (left: ReadingProgress | undefined, right: ReadingProgress): boolean =>
  Boolean(left && Date.parse(left.lastReadAt) > Date.parse(right.lastReadAt));

const cacheBook =
  (incoming: OfflineBook): Mutation =>
  ({ book, pending }) => {
    let progress = incoming.progress;
    if (book && newer(book.progress, progress)) progress = book.progress;
    if (pending && !newer(progress, pending)) progress = pending;
    return { book: { ...incoming, progress } };
  };

const queue =
  (action: PendingProgress): Mutation =>
  ({ book, pending }) => {
    if (newer(pending, action)) return {};
    return {
      pending: action,
      ...(book && !newer(book.progress, action)
        ? { book: { ...book, progress: action, lastAccessedAt: action.lastReadAt } }
        : {}),
    };
  };

const acknowledge =
  (action: PendingProgress, server: ReadingProgress | null): Mutation =>
  ({ book, pending }) => {
    if (
      !pending ||
      pending.actionId !== action.actionId ||
      pending.lastReadAt !== action.lastReadAt
    )
      return {};
    if (
      !book ||
      !server ||
      (newer(book.progress, server) && book.progress.lastReadAt !== action.lastReadAt)
    )
      return { pending: null };
    return {
      pending: null,
      book: server.completed
        ? null
        : { ...book, progress: server, lastAccessedAt: server.lastReadAt },
    };
  };
export const OFFLINE_READER_DATABASE_VERSION = 2;
const BOOKS_STORE = 'books';
const PROGRESS_STORE = 'progress';
export const OFFLINE_BOOTSTRAP_STORE = 'bootstrap';

type StoredBook = OfflineBook & { key: string };
type StoredProgress = PendingProgress & { key: string };

const recordKey = (accountId: string, fileId: number): string => `${accountId}:${fileId}`;

export const openOfflineReaderDatabase = (): Promise<IDBDatabase> =>
  new Promise((resolve, reject) => {
    const request = indexedDB.open(OFFLINE_READER_DATABASE_NAME, OFFLINE_READER_DATABASE_VERSION);
    request.addEventListener('error', () =>
      reject(request.error ?? new Error('Unable to open offline storage')),
    );
    request.addEventListener('upgradeneeded', () => {
      const database = request.result;
      if (!database.objectStoreNames.contains(BOOKS_STORE)) {
        const books = database.createObjectStore(BOOKS_STORE, { keyPath: 'key' });
        books.createIndex('accountId', 'accountId', { unique: false });
      }
      if (!database.objectStoreNames.contains(PROGRESS_STORE)) {
        const progress = database.createObjectStore(PROGRESS_STORE, { keyPath: 'key' });
        progress.createIndex('accountId', 'accountId', { unique: false });
      }
      if (!database.objectStoreNames.contains(OFFLINE_BOOTSTRAP_STORE)) {
        database.createObjectStore(OFFLINE_BOOTSTRAP_STORE, { keyPath: 'key' });
      }
    });
    request.addEventListener('success', () => resolve(request.result));
  });

const requestResult = <T>(request: IDBRequest<T>): Promise<T> =>
  new Promise((resolve, reject) => {
    request.addEventListener('success', () => resolve(request.result));
    request.addEventListener('error', () =>
      reject(request.error ?? new Error('Offline storage request failed')),
    );
  });

const transactionComplete = (transaction: IDBTransaction): Promise<void> =>
  new Promise((resolve, reject) => {
    transaction.addEventListener('complete', () => resolve());
    transaction.addEventListener('error', () =>
      reject(transaction.error ?? new Error('Offline storage transaction failed')),
    );
    transaction.addEventListener('abort', () =>
      reject(transaction.error ?? new Error('Offline storage transaction aborted')),
    );
  });

const withoutKey = <T extends { key: string }>(record: T): Omit<T, 'key'> => {
  const { key: _key, ...value } = record;
  return value;
};

/** Browser IndexedDB implementation. It deliberately stores all values under an account id. */
export class IndexedDbOfflineReadingStore implements OfflineReadingStore {
  async getBook(accountId: string, fileId: number): Promise<OfflineBook | null> {
    const database = await openOfflineReaderDatabase();
    try {
      const transaction = database.transaction(BOOKS_STORE, 'readonly');
      const record = await requestResult(
        transaction.objectStore(BOOKS_STORE).get(recordKey(accountId, fileId)),
      );
      await transactionComplete(transaction);
      return record ? (withoutKey(record as StoredBook) as OfflineBook) : null;
    } finally {
      database.close();
    }
  }

  async listBooks(accountId: string): Promise<OfflineBook[]> {
    return this.listByAccount<StoredBook, OfflineBook>(BOOKS_STORE, accountId);
  }

  async putBook(book: OfflineBook): Promise<void> {
    await this.mutate(book.accountId, book.fileId, cacheBook(book));
  }

  async deleteBook(accountId: string, fileId: number): Promise<void> {
    await this.delete(BOOKS_STORE, recordKey(accountId, fileId));
  }

  async getPendingProgress(accountId: string, fileId: number): Promise<PendingProgress | null> {
    const database = await openOfflineReaderDatabase();
    try {
      const transaction = database.transaction(PROGRESS_STORE, 'readonly');
      const record = await requestResult(
        transaction.objectStore(PROGRESS_STORE).get(recordKey(accountId, fileId)),
      );
      await transactionComplete(transaction);
      return record ? (withoutKey(record as StoredProgress) as PendingProgress) : null;
    } finally {
      database.close();
    }
  }

  async listPendingProgress(accountId: string): Promise<PendingProgress[]> {
    return this.listByAccount<StoredProgress, PendingProgress>(PROGRESS_STORE, accountId);
  }

  async putPendingProgress(progress: PendingProgress): Promise<void> {
    await this.mutate(progress.accountId, progress.fileId, queue(progress));
  }

  async acknowledge(action: PendingProgress, server: ReadingProgress | null) {
    await this.mutate(action.accountId, action.fileId, acknowledge(action, server));
  }

  async deletePendingProgress(accountId: string, fileId: number): Promise<void> {
    await this.delete(PROGRESS_STORE, recordKey(accountId, fileId));
  }

  async clearAccount(accountId: string): Promise<void> {
    const database = await openOfflineReaderDatabase();
    try {
      const transaction = database.transaction([BOOKS_STORE, PROGRESS_STORE], 'readwrite');
      const deletes = [BOOKS_STORE, PROGRESS_STORE].map((storeName) => {
        const index = transaction.objectStore(storeName).index('accountId');
        const range = IDBKeyRange.only(accountId);
        return new Promise<void>((resolve, reject) => {
          const request = index.openCursor(range);
          request.addEventListener('error', () =>
            reject(request.error ?? new Error('Unable to clear offline account')),
          );
          request.addEventListener('success', () => {
            const cursor = request.result;
            if (!cursor) {
              resolve();
              return;
            }
            cursor.delete();
            cursor.continue();
          });
        });
      });
      await Promise.all(deletes);
      await transactionComplete(transaction);
    } finally {
      database.close();
    }
  }

  private async listByAccount<T extends { key: string }, R>(
    storeName: string,
    accountId: string,
  ): Promise<R[]> {
    const database = await openOfflineReaderDatabase();
    try {
      const transaction = database.transaction(storeName, 'readonly');
      const records = await requestResult(
        transaction.objectStore(storeName).index('accountId').getAll(IDBKeyRange.only(accountId)),
      );
      await transactionComplete(transaction);
      return (records as T[]).map((record) => withoutKey(record) as R);
    } finally {
      database.close();
    }
  }

  // The comparison and both writes must share a read-write transaction. A
  // second tab may turn the page before an older server response arrives.
  private async mutate(accountId: string, fileId: number, change: Mutation): Promise<void> {
    const database = await openOfflineReaderDatabase();
    try {
      const key = recordKey(accountId, fileId);
      const transaction = database.transaction([BOOKS_STORE, PROGRESS_STORE], 'readwrite');
      const books = transaction.objectStore(BOOKS_STORE);
      const actions = transaction.objectStore(PROGRESS_STORE);
      const [book, pending] = await Promise.all([
        requestResult(books.get(key)) as Promise<StoredBook | undefined>,
        requestResult(actions.get(key)) as Promise<StoredProgress | undefined>,
      ]);
      const next = change({ book, pending });
      if (next.book === null) books.delete(key);
      else if (next.book) books.put({ ...next.book, key });
      if (next.pending === null) actions.delete(key);
      else if (next.pending) actions.put({ ...next.pending, key });
      await transactionComplete(transaction);
    } finally {
      database.close();
    }
  }

  private async delete(storeName: string, key: string): Promise<void> {
    const database = await openOfflineReaderDatabase();
    try {
      const transaction = database.transaction(storeName, 'readwrite');
      await requestResult(transaction.objectStore(storeName).delete(key));
      await transactionComplete(transaction);
    } finally {
      database.close();
    }
  }
}

/** Small in-memory implementation for deterministic unit tests and SSR adapters. */
export class MemoryOfflineReadingStore implements OfflineReadingStore {
  private readonly books = new Map<string, OfflineBook>();
  private readonly progress = new Map<string, PendingProgress>();

  async getBook(accountId: string, fileId: number): Promise<OfflineBook | null> {
    return this.books.get(recordKey(accountId, fileId)) ?? null;
  }

  async listBooks(accountId: string): Promise<OfflineBook[]> {
    return [...this.books.values()].filter((entry) => entry.accountId === accountId);
  }

  async putBook(book: OfflineBook): Promise<void> {
    this.mutate(book.accountId, book.fileId, cacheBook(book));
  }

  async deleteBook(accountId: string, fileId: number): Promise<void> {
    this.books.delete(recordKey(accountId, fileId));
  }

  async getPendingProgress(accountId: string, fileId: number): Promise<PendingProgress | null> {
    return this.progress.get(recordKey(accountId, fileId)) ?? null;
  }

  async listPendingProgress(accountId: string): Promise<PendingProgress[]> {
    return [...this.progress.values()].filter((entry) => entry.accountId === accountId);
  }

  async putPendingProgress(progress: PendingProgress): Promise<void> {
    this.mutate(progress.accountId, progress.fileId, queue(progress));
  }

  async acknowledge(action: PendingProgress, server: ReadingProgress | null) {
    this.mutate(action.accountId, action.fileId, acknowledge(action, server));
  }

  private mutate(accountId: string, fileId: number, change: Mutation) {
    const key = recordKey(accountId, fileId);
    const next = change({ book: this.books.get(key), pending: this.progress.get(key) });
    if (next.book === null) this.books.delete(key);
    else if (next.book) this.books.set(key, next.book);
    if (next.pending === null) this.progress.delete(key);
    else if (next.pending) this.progress.set(key, next.pending);
  }

  async deletePendingProgress(accountId: string, fileId: number): Promise<void> {
    this.progress.delete(recordKey(accountId, fileId));
  }

  async clearAccount(accountId: string): Promise<void> {
    for (const book of await this.listBooks(accountId)) {
      this.books.delete(recordKey(accountId, book.fileId));
    }
    for (const update of await this.listPendingProgress(accountId)) {
      this.progress.delete(recordKey(accountId, update.fileId));
    }
  }
}
