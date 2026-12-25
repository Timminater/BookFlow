import { collapse, compare, isCFI } from 'foliate-js/epubcfi.js';

import type { ReaderAdapter, ReaderFile, ReaderLocator, ReaderPreferences } from './types';

const clampProgression = (progression: number): number => Math.max(0, Math.min(1, progression));

const fractionFromLocator = (value: string): number | null => {
  if (!value.startsWith('fraction:')) return null;
  const fraction = Number(value.slice('fraction:'.length));
  return Number.isFinite(fraction) ? clampProgression(fraction) : null;
};

// A Kobo sentence maps to a point, but Foliate reports the whole visible page.
const visibleCfiContains = (point: string, visible: string): boolean => {
  if (!isCFI.test(point) || !isCFI.test(visible) || !/:\d+\)$/.test(point)) return false;
  try {
    // Foliate's parser tolerates malformed offsets. Only trust a round-tripping point.
    if (collapse(point) !== point) return false;
    const start = collapse(visible);
    const end = collapse(visible, true);
    return compare(start, end) < 0 && compare(start, point) <= 0 && compare(point, end) <= 0;
  } catch {
    return false;
  }
};

const locatorMatches = (requested: ReaderLocator, current: ReaderLocator | null): boolean => {
  if (!current) return false;
  const requestedFraction = fractionFromLocator(requested.value);
  if (requestedFraction !== null) {
    return Math.abs(current.progression - requestedFraction) < 0.01;
  }
  if (requested.value && current.value === requested.value) return true;
  return visibleCfiContains(requested.value, current.value);
};

/**
 * Restore an exact locator and verify the adapter published that location.
 * A failed or stale locator falls back to the persisted percentage so the
 * reader remains usable when a file was replaced or its structure changed.
 */
export const restoreReaderLocator = async (
  adapter: ReaderAdapter,
  initialLocator: ReaderLocator | null | undefined,
): Promise<ReaderLocator | null> => {
  if (!initialLocator) return adapter.getLocator();

  if (initialLocator.value) {
    try {
      await adapter.goTo(initialLocator.value);
    } catch (caught: unknown) {
      console.warn(
        'Failed to restore the saved reader locator; using percentage fallback.',
        caught,
      );
    }
    const restored = adapter.getLocator();
    if (locatorMatches(initialLocator, restored)) return restored;
    console.warn(
      'Saved reader locator was not confirmed; using percentage fallback.',
      initialLocator.value,
    );
  }

  try {
    await adapter.goTo(`fraction:${clampProgression(initialLocator.progression)}`);
  } catch (caught: unknown) {
    console.warn('Failed to restore the reader percentage fallback.', caught);
  }
  return adapter.getLocator();
};

export interface ReaderAdapterInitializationOptions {
  adapter: ReaderAdapter;
  container: HTMLElement;
  file: ReaderFile;
  initialLocator: ReaderLocator | null | undefined;
  preferences: ReaderPreferences;
  isDisposed: () => boolean;
  onLocator: (locator: ReaderLocator) => void;
}

/** Run the one-time open sequence before subscribing to reader progress. */
export const initializeReaderAdapter = async ({
  adapter,
  container,
  file,
  initialLocator,
  preferences,
  isDisposed,
  onLocator,
}: ReaderAdapterInitializationOptions): Promise<(() => void) | null> => {
  await adapter.open(container, file);
  if (isDisposed()) return null;
  await adapter.setPreferences(preferences);
  if (isDisposed()) return null;
  await restoreReaderLocator(adapter, initialLocator);
  if (isDisposed()) return null;
  const current = adapter.getLocator();
  // Publishing the page range on open would sync its first sentence back to
  // the Kobo. Keep the saved point until the reader actually changes pages.
  if (current && initialLocator && visibleCfiContains(initialLocator.value, current.value)) {
    onLocator({ ...current, value: initialLocator.value, progression: initialLocator.progression });
    let onOpeningPage = true;
    return adapter.subscribe((next) => {
      if (onOpeningPage && next.value === current.value) return;
      onOpeningPage = false;
      onLocator(next);
    });
  }
  if (current) onLocator(current);
  return adapter.subscribe(onLocator);
};
