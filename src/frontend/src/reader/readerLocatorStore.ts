import { getBasePath } from '../utils/basePath';
import type { ReaderLocator } from './types';

// Legacy v1 keys have no owner. Never assign them to the next person to log in.
const locatorKey = (accountId: string, bookId: number, fileId: number): string =>
  `bookflow-reader-locator-v2:${JSON.stringify([getBasePath(), accountId, bookId, fileId])}`;

export const loadReaderLocator = (
  accountId: string,
  bookId: number,
  fileId: number,
): ReaderLocator | null => {
  try {
    const raw = window.localStorage.getItem(locatorKey(accountId, bookId, fileId));
    if (!raw) return null;
    const value: unknown = JSON.parse(raw);
    if (
      !value ||
      typeof value !== 'object' ||
      !('value' in value) ||
      !('progression' in value) ||
      typeof value.value !== 'string' ||
      typeof value.progression !== 'number'
    ) {
      return null;
    }
    return {
      value: value.value,
      progression: Math.max(0, Math.min(1, value.progression)),
      ...('updatedAt' in value && typeof value.updatedAt === 'string'
        ? { updatedAt: value.updatedAt }
        : {}),
    };
  } catch {
    return null;
  }
};

export const saveReaderLocator = (
  accountId: string,
  bookId: number,
  fileId: number,
  locator: ReaderLocator,
): void => {
  try {
    window.localStorage.setItem(
      locatorKey(accountId, bookId, fileId),
      JSON.stringify({ ...locator, updatedAt: locator.updatedAt ?? new Date().toISOString() }),
    );
  } catch {
    // Exact position is a convenience. The server-side percentage still syncs.
  }
};
