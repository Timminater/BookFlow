// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';

import { LanguageProvider } from '../contexts/LanguageContext';
import { SeriesNext } from '../library/SeriesNext';
import { SmartShelves } from '../library/SmartShelves';
import { StorageOverview } from '../pages/BookHealth';
import { requestV1 } from '../services/v1Api';

vi.mock('../services/v1Api', () => ({ requestV1: vi.fn(), v1Api: { createMonitor: vi.fn() } }));
const call = vi.mocked(requestV1);
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it('previews Kobo membership before saving an unread shelf and applies the saved filters', async () => {
  const filters = {
    q: 'Island',
    format: 'epub',
    reading: 'unread',
    sort: 'title',
    file_state: 'all',
  };
  const apply = vi.fn();
  const refresh = vi.fn();
  const draft = { name: 'Stories', filters, kobo: true };
  const preview = {
    members: [{ id: 2, title: 'Island' }],
    add: [{ id: 2, title: 'Island' }],
    remove: [],
  };
  call
    .mockResolvedValueOnce({ items: [] })
    .mockResolvedValueOnce({ preview, saved: false })
    .mockResolvedValueOnce({ items: [{ ...draft, id: 8, version: 1 }], saved: true, preview });
  render(
    <LanguageProvider>
      <SmartShelves filters={filters} koboEnabled apply={apply} refresh={refresh} />
    </LanguageProvider>,
  );
  fireEvent.click(screen.getByText(/Save filters as shelf/));
  fireEvent.change(screen.getByLabelText('Shelf name'), { target: { value: 'Stories' } });
  fireEvent.click(screen.getByRole('checkbox'));
  fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
  await screen.findByText(/Add to Kobo/);
  expect(refresh).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  fireEvent.click(await screen.findByText('Stories · Kobo'));
  expect(apply).toHaveBeenCalledWith(filters);
  expect(refresh).toHaveBeenCalledOnce();
  expect(call.mock.calls[2]?.[1]?.body).toContain('"confirm"');
});

it('suggests the entitled file without requesting a book and hides the finished volume', async () => {
  call
    .mockResolvedValueOnce({
      items: [{ series: 'Sequence', finished_id: 4, book: { id: 5, title: 'Next', file_id: 14 } }],
    })
    .mockResolvedValueOnce({ ok: true });
  render(
    <LanguageProvider>
      <MemoryRouter>
        <SeriesNext />
      </MemoryRouter>
    </LanguageProvider>,
  );
  expect((await screen.findByRole('link', { name: 'Read' })).getAttribute('href')).toBe(
    '/library/5/read/14',
  );
  expect(call).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole('button', { name: 'Hide' }));
  await waitFor(() => expect(screen.queryByText('Next')).toBeNull());
  expect(call).toHaveBeenLastCalledWith('/library/next-in-series/4', { method: 'DELETE' });
});

it('shows missing archive records separately from actual backup files', async () => {
  call.mockResolvedValueOnce({
    present: 2,
    missing: 7,
    verified_at: null,
    archive_bytes: 1048576,
    uncompressed: { database: 2097152 },
    free_bytes: 3145728,
  });
  render(
    <LanguageProvider>
      <StorageOverview revision="one" />
    </LanguageProvider>,
  );
  expect(await screen.findByText(/Archives present · 2/)).toBeTruthy();
  expect(screen.getByText(/7 records without/)).toBeTruthy();
});
