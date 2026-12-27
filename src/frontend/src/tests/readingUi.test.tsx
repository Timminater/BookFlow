// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { prepareSetup } from '../components/OnboardingModal';
import { LanguageProvider } from '../contexts/LanguageContext';
import { translations } from '../i18n/translations';
import { KoboDeliveryStatus } from '../library/KoboDeliveryStatus';
import { LibraryNavigation } from '../library/LibraryNavigation';
import { LibraryPage } from '../library/LibraryPage';
import { requestStatusLabel } from '../pages/requestsPresentation';
import { v1Api, type KoboDelivery } from '../services/v1Api';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
});
const delivery: KoboDelivery = {
  enabled: true,
  paired: true,
  device_label: 'Kobo',
  books: [
    {
      book_id: 7,
      file_id: 12,
      updated_at: '2026-03-15T11:00:00Z',
      status: 'skipped',
      reason: 'invalid_epub',
    },
  ],
};

describe('Kobo delivery evidence', () => {
  it('distinguishes no device from a selected book and ignores unrelated evidence', () => {
    localStorage.setItem('bookflow-language', 'nl');
    render(
      <MemoryRouter>
        <LanguageProvider>
          <KoboDeliveryStatus
            bookId={7}
            delivery={{ ...delivery, paired: false }}
            refresh={vi.fn()}
          />
          <KoboDeliveryStatus bookId={8} delivery={delivery} refresh={vi.fn()} />
        </LanguageProvider>
      </MemoryRouter>,
    );
    expect(screen.getByText(/geen e-reader gekoppeld/)).toBeTruthy();
    expect(screen.getByText('Wacht op de volgende synchronisatie')).toBeTruthy();
    expect(screen.queryByText(/gesynchroniseerd/i)).toBeNull();
    expect(screen.queryByText(/overgeslagen/i)).toBeNull();
    expect(screen.getByRole('link').getAttribute('href')).toBe('/settings?tab=kobo');
  });
  it('reoffers only the skipped book, refreshing after acknowledgement', async () => {
    localStorage.setItem('bookflow-language', 'nl');
    const retry = vi.spyOn(v1Api, 'retryKoboBook').mockResolvedValue({ book_id: 7, revision: 20 });
    const refresh = vi.fn();
    render(
      <MemoryRouter>
        <LanguageProvider>
          <KoboDeliveryStatus bookId={7} delivery={delivery} refresh={refresh} />
        </LanguageProvider>
      </MemoryRouter>,
    );
    expect(screen.getByText('De EPUB kon niet worden verwerkt.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Opnieuw aanbieden' }));
    expect(retry).toHaveBeenCalledWith(7);
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
  });
  it('offers the correct destination for an empty selection', async () => {
    localStorage.setItem('bookflow-language', 'nl');
    const list = vi
      .spyOn(v1Api, 'library')
      .mockResolvedValue({ items: [], offset: 0, limit: 30, total: 0 });
    vi.spyOn(v1Api, 'koboDelivery').mockResolvedValue({ ...delivery, books: [] });
    render(
      <MemoryRouter>
        <LanguageProvider>
          <LibraryPage koboOnly koboEnabled />
        </LanguageProvider>
      </MemoryRouter>,
    );
    expect(await screen.findByText('Nog geen boeken voor Kobo')).toBeTruthy();
    expect(
      screen.getByRole('link', { name: 'Kies uit mijn bibliotheek' }).getAttribute('href'),
    ).toBe('/library');
    expect(list).toHaveBeenCalledWith(expect.objectContaining({ shelf: 'kobo' }));
  });
});

describe('Progressive setup and localization', () => {
  it('defers incomplete external sources while preserving the working choices', () => {
    const result = prepareSetup({
      METADATA_PROVIDER: 'hardcover',
      HARDCOVER_API_KEY: '  ',
      ONBOARDING_RELEASE_SOURCES: ['direct_download', 'prowlarr', 'irc'],
      PROWLARR_URL: 'http://localhost',
      PROWLARR_API_KEY: 'test',
    });
    expect(result.settings.METADATA_PROVIDER).toBe('');
    expect(result.settings.ONBOARDING_RELEASE_SOURCES).toEqual(['prowlarr']);
    expect(prepareSetup({ METADATA_PROVIDER: 'openlibrary' }).provider).toBe('openlibrary');
    expect(
      prepareSetup({ METADATA_PROVIDER: 'googlebooks', GOOGLEBOOKS_API_KEY: 'test' }).provider,
    ).toBe('googlebooks');
  });
  it('uses the same status label as the catalog', () => {
    for (const dict of [translations.nl, translations.en]) {
      expect(requestStatusLabel('pending_approval', (key) => dict[key])).toBe(
        dict['catalogDetail.request.pending_approval'],
      );
      expect(dict['offline.availableBadge']).not.toContain('Â');
    }
  });
  it('removes the closed drawer from keyboard navigation', () => {
    render(
      <MemoryRouter>
        <LanguageProvider>
          <LibraryNavigation isOpen={false} onClose={vi.fn()} isAdmin />
        </LanguageProvider>
      </MemoryRouter>,
    );
    expect(document.querySelector('aside')?.hasAttribute('inert')).toBe(true);
  });
});
