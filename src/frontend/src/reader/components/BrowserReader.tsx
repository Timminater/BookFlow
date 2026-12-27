import {
  useCallback,
  useLayoutEffect,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
} from 'react';

import { useLanguage } from '../../contexts/LanguageContext';
import { useDependencyEffect } from '../../hooks/useMountEffect';
import type { ReaderAdapterFactory } from '../adapters/unavailableAdapter';
import { initializeReaderAdapter, locatorMatches } from '../readerInitialization';
import { keyboardNavigationAction, tapZoneAction } from '../readerNavigation';
import { loadReaderPreferences, saveReaderPreferences } from '../readerPreferences';
import type {
  ReaderAdapter,
  ReaderFile,
  ReaderLocator,
  ReaderProgress,
  ReaderPreferences,
  ReaderTocItem,
} from '../types';
import { ReaderLookup } from './ReaderLookup';
import { ReaderSettingsPanel } from './ReaderSettingsPanel';
import { ReaderTocPanel } from './ReaderTocPanel';
import { ReaderToolbar } from './ReaderToolbar';

interface BrowserReaderProps {
  file: ReaderFile;
  initialLocator?: ReaderLocator | null;
  serverProgress?: ReaderProgress | null;
  adapterFactory: ReaderAdapterFactory;
  onBack: () => void;
  onProgressChange: (locator: ReaderLocator) => void;
  onDownload: () => Promise<void>;
}

const targetIsInteractive = (target: EventTarget | null): boolean => {
  if (!(target instanceof Element)) return false;
  return Boolean(target.closest('a, button, input, select, textarea, [contenteditable="true"]'));
};

const themeClass = (theme: ReaderPreferences['theme']): string => {
  if (theme === 'dark') return 'bg-slate-950 text-slate-100';
  if (theme === 'sepia') return 'bg-[#f4ecd8] text-[#433422]';
  return 'bg-white text-slate-900';
};

export const BrowserReader = ({
  file,
  initialLocator,
  serverProgress,
  adapterFactory,
  onBack,
  onProgressChange,
  onDownload,
}: BrowserReaderProps) => {
  const nl = useLanguage().language === 'nl';
  const [lookup, setLookup] = useState<{
    mode: 'search' | 'history';
    adapter: ReaderAdapter;
  } | null>(null);
  const [estimated, setEstimated] = useState(false);
  const [preview, setPreview] = useState(false);
  const [jumping, setJumping] = useState(false);
  const [jumpFailed, setJumpFailed] = useState(false);
  const returnPoint = useRef<ReaderLocator | null>(null);
  const viewportRef = useRef<HTMLDivElement>(null);
  const adapterRef = useRef<ReaderAdapter | null>(null);
  const preferencesRef = useRef<ReaderPreferences>(loadReaderPreferences());
  const pointerRef = useRef<{ x: number; y: number; moved: boolean } | null>(null);
  const [preferences, setPreferences] = useState<ReaderPreferences>(loadReaderPreferences);
  const [position, setPosition] = useState<ReaderLocator>({ value: '', progression: 0 });
  const [toc, setToc] = useState<ReaderTocItem[]>([]);
  const [controlsVisible, setControlsVisible] = useState(true);
  const [tocOpen, setTocOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  useLayoutEffect(() => {
    preferencesRef.current = preferences;
  }, [preferences]);

  const handleLocator = useCallback(
    (locator: ReaderLocator) => {
      const normalized: ReaderLocator = {
        ...locator,
        progression: Math.max(0, Math.min(1, locator.progression)),
      };
      setPosition(normalized);
      if (!returnPoint.current && !normalized.presentationOnly) onProgressChange(normalized);
    },
    [onProgressChange],
  );

  const reportReaderError = useCallback((caught: unknown) => {
    setError(caught instanceof Error ? caught.message : 'The book could not be displayed.');
    setLoading(false);
  }, []);

  const runReaderAction = useCallback(
    (action: () => Promise<void> | void) => {
      void Promise.resolve().then(action).catch(reportReaderError);
    },
    [reportReaderError],
  );

  const navigate = useCallback(
    (direction: 'previous' | 'next') => {
      const adapter = adapterRef.current;
      if (!adapter) return;
      runReaderAction(() => (direction === 'previous' ? adapter.previous() : adapter.next()));
    },
    [runReaderAction],
  );

  useDependencyEffect(() => {
    const container = viewportRef.current;
    if (!container) return undefined;
    let disposed = false;
    let unsubscribe: (() => void) | null = null;
    let unsubscribeErrors: (() => void) | null = null;
    setLoading(true);
    setError(null);
    void adapterFactory(file)
      .then(async (adapter) => {
        if (disposed) {
          adapter.close();
          return;
        }
        adapterRef.current = adapter;
        unsubscribe = await initializeReaderAdapter({
          adapter,
          container,
          file,
          initialLocator,
          preferences: preferencesRef.current,
          isDisposed: () => disposed,
          onLocator: handleLocator,
          // Rendering the restored page is not a new reading action.
          onOpenLocator: setPosition,
        });
        if (disposed || !unsubscribe) return;
        unsubscribeErrors = adapter.subscribeErrors?.(reportReaderError) ?? null;
        setEstimated(
          Boolean(
            initialLocator &&
            (!initialLocator.value ||
              initialLocator.value.startsWith('fraction:') ||
              !locatorMatches(initialLocator, adapter.getLocator())),
          ),
        );
        setToc(adapter.getToc());
        setLoading(false);
      })
      .catch((caught: unknown) => {
        if (!disposed) {
          setError(caught instanceof Error ? caught.message : 'The book could not be opened.');
          setLoading(false);
        }
      });
    return () => {
      disposed = true;
      unsubscribeErrors?.();
      unsubscribe?.();
      adapterRef.current?.close();
      adapterRef.current = null;
    };
  }, [adapterFactory, file, handleLocator, initialLocator, reportReaderError]);

  useDependencyEffect(() => {
    saveReaderPreferences(preferences);
    const adapter = adapterRef.current;
    if (adapter) void adapter.setPreferences(preferences);
  }, [preferences]);

  useDependencyEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (tocOpen || settingsOpen || lookup || jumping || targetIsInteractive(event.target)) return;
      const action = keyboardNavigationAction(event);
      if (!action) return;
      event.preventDefault();
      navigate(action);
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [navigate, settingsOpen, tocOpen, lookup, jumping]);

  const openLookup = (mode: 'search' | 'history') => {
    const adapter = adapterRef.current;
    if (!adapter) return;
    setTocOpen(false);
    setSettingsOpen(false);
    setLookup({ mode, adapter });
    setJumpFailed(false);
  };

  const finishPreview = () => {
    adapterRef.current?.clearSearch?.();
    returnPoint.current = null;
    setPreview(false);
  };

  const jump = async (intent: 'preview' | 'restore' | 'return', target: ReaderLocator) => {
    const adapter = adapterRef.current;
    if (!adapter || jumping) return;
    setLookup(null);
    setJumpFailed(false);
    returnPoint.current ??= position.value
      ? position
      : { value: `fraction:${position.progression}`, progression: position.progression };
    setJumping(true);
    setPreview(true);
    try {
      await adapter.goTo(target.value);
      const current = adapter.getLocator();
      if (!current || (intent === 'restore' && !locatorMatches(target, current))) {
        setJumpFailed(true);
        return;
      }
      setPosition(intent === 'restore' ? target : current);
      if (intent !== 'preview') {
        finishPreview();
        if (intent === 'restore') onProgressChange(target);
      }
    } catch {
      setJumpFailed(true);
    } finally {
      setJumping(false);
    }
  };

  const applyPreferences = (next: ReaderPreferences) => setPreferences(next);

  const handlePointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    pointerRef.current = { x: event.clientX, y: event.clientY, moved: false };
  };

  const handlePointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const start = pointerRef.current;
    if (!start) return;
    if (Math.hypot(event.clientX - start.x, event.clientY - start.y) > 8) start.moved = true;
  };

  const handlePointerUp = (event: ReactPointerEvent<HTMLDivElement>) => {
    const start = pointerRef.current;
    pointerRef.current = null;
    if (!start || start.moved || window.getSelection()?.toString()) return;
    const action = tapZoneAction(
      event.clientX,
      window.innerWidth,
      targetIsInteractive(event.target),
    );
    if (action === 'toggle-controls') setControlsVisible((visible) => !visible);
    if (action === 'previous' || action === 'next') navigate(action);
  };

  const toggleFullscreen = () => {
    const element = viewportRef.current?.parentElement;
    if (!element) return;
    if (document.fullscreenElement) {
      void document.exitFullscreen();
    } else {
      void element.requestFullscreen?.();
    }
  };

  return (
    <section className={`fixed inset-0 z-50 overflow-hidden ${themeClass(preferences.theme)}`}>
      <ReaderToolbar
        title={file.title}
        controlsVisible={controlsVisible}
        position={position}
        preferences={preferences}
        onBack={onBack}
        onToggleToc={() => {
          setTocOpen((open) => !open);
          setSettingsOpen(false);
        }}
        onToggleSettings={() => {
          setSettingsOpen((open) => !open);
          setTocOpen(false);
        }}
        onSearch={
          !loading && ['epub', 'kepub'].includes(file.format.toLowerCase())
            ? () => openLookup('search')
            : undefined
        }
        onHistory={!loading && serverProgress ? () => openLookup('history') : undefined}
        onToggleFullscreen={toggleFullscreen}
        onDownload={onDownload}
      />
      {lookup && (
        <ReaderLookup
          mode={lookup.mode}
          adapter={lookup.adapter}
          progress={serverProgress}
          estimated={estimated}
          onClose={() => {
            lookup.adapter.clearSearch?.();
            setLookup(null);
          }}
          onPreview={(value) => {
            void jump('preview', { value, progression: 0 });
          }}
          onRestore={(locator) => {
            void jump('restore', locator);
          }}
        />
      )}
      {preview && (
        <div className="absolute inset-x-2 bottom-[calc(0.75rem+env(safe-area-inset-bottom))] z-20 mx-auto flex max-w-md flex-wrap items-center justify-center gap-2 rounded-xl bg-slate-950 p-2 text-sm text-white shadow-xl">
          {jumpFailed && (
            <p role="alert" className="w-full text-center">
              {nl ? 'Deze plek kon niet worden bevestigd.' : 'Could not confirm this position.'}
            </p>
          )}
          <button
            type="button"
            className="min-h-11 flex-1 rounded-md border border-white/40 px-2"
            disabled={jumping}
            onClick={() => {
              if (returnPoint.current) void jump('return', returnPoint.current);
            }}
          >
            {nl ? 'Terug naar mijn leesplek' : 'Return to my place'}
          </button>
          <button
            type="button"
            className="min-h-11 flex-1 rounded-md bg-sky-700 px-2"
            disabled={jumping}
            onClick={() => {
              finishPreview();
              onProgressChange(position);
            }}
          >
            {nl ? 'Hier verder lezen' : 'Continue here'}
          </button>
        </div>
      )}
      {tocOpen && (
        <ReaderTocPanel
          items={toc}
          onClose={() => setTocOpen(false)}
          onSelect={(item) => {
            const adapter = adapterRef.current;
            const href = item.href;
            if (href && adapter) runReaderAction(() => adapter.goTo(href));
            setTocOpen(false);
          }}
        />
      )}
      {settingsOpen && (
        <ReaderSettingsPanel
          preferences={preferences}
          onChange={applyPreferences}
          onClose={() => setSettingsOpen(false)}
        />
      )}
      <div
        ref={viewportRef}
        className="h-full w-full pt-[calc(3rem+env(safe-area-inset-top))]"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        aria-busy={loading}
      />
      {loading && !error && (
        <p className="pointer-events-none absolute inset-0 grid place-items-center text-sm opacity-70">
          {nl ? 'Boek openen…' : 'Opening book…'}
        </p>
      )}
      {error && (
        <div className="absolute inset-0 grid place-items-center p-6">
          <div className="max-w-md rounded-lg border border-red-400/35 bg-red-500/10 p-5 text-center">
            <p className="font-medium">
              {nl ? 'Kan dit boek niet openen' : 'Unable to open this book'}
            </p>
            <p className="mt-2 text-sm opacity-80">{error}</p>
            <button
              type="button"
              className="mt-4 rounded bg-sky-700 px-3 py-2 text-sm text-white"
              onClick={onBack}
            >
              {nl ? 'Terug naar boek' : 'Back to book'}
            </button>
          </div>
        </div>
      )}
    </section>
  );
};
