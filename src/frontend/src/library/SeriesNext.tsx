import { useState } from 'react';
import { Link } from 'react-router-dom';

import { useLanguage } from '../contexts/LanguageContext';
import { useDependencyEffect } from '../hooks/useMountEffect';
import { requestV1, v1Api } from '../services/v1Api';

type Suggestion = {
  finished_id: number;
  series: string;
  position: number;
  author: string;
  following: boolean;
  book: null | {
    id: number;
    title: string;
    series_position: number;
    file_id: number | null;
    available: boolean;
    requested: boolean;
    cover_url: string | null;
  };
};
type Response = { items: Suggestion[]; provider: string | null };
const endpoint = '/library/next-in-series';
export function SeriesNext() {
  const { t } = useLanguage();
  const [data, setData] = useState<Response>({ items: [], provider: null });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  useDependencyEffect(() => {
    let live = true;
    void requestV1<Response>(endpoint)
      .then((result) => {
        if (live) setData(result);
      })
      .catch(() => {
        if (live) setError(true);
      });
    return () => {
      live = false;
    };
  }, []);
  const change = async (item: Suggestion, hide: boolean) => {
    setBusy(true);
    setError(false);
    try {
      if (hide) await requestV1(endpoint + '/' + item.finished_id, { method: 'DELETE' });
      else
        await v1Api.createMonitor({
          type: 'series',
          action: 'notify',
          query: item.series,
          provider: data.provider,
          add_to_kobo: false,
        });
      setData((current) => ({
        ...current,
        items: hide
          ? current.items.filter((i) => i !== item)
          : current.items.map((i) => (i === item ? { ...i, following: true } : i)),
      }));
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  };
  if (!data.items.length && !error) return null;
  return (
    <section className="space-y-3">
      <h2 className="text-xl font-semibold">{t('seriesNext.nextInYourSeries')}</h2>
      {error && <p role="alert">{t('seriesNext.couldNotUpdateSeriesRecommendations')}</p>}
      <div className="grid gap-3 md:grid-cols-2">
        {data.items.map((item) => {
          const book = item.book;
          let label = t('seriesNext.request');
          if (book?.requested) label = t('seriesNext.viewRequest');
          if (book?.available) label = t('seriesNext.viewBook');
          if (book?.file_id) label = t('seriesNext.read');
          return (
            <article
              className="bookflow-panel flex min-w-0 items-center gap-4 rounded-2xl p-4"
              key={item.finished_id}
            >
              {book?.cover_url && (
                <img
                  loading="lazy"
                  className="w-16 shrink-0 rounded-md"
                  src={book.cover_url}
                  alt=""
                />
              )}
              <div className="min-w-0 flex-1 wrap-anywhere">
                <p className="text-xs opacity-80">
                  {item.author} · {item.series} ·{' '}
                  {book ? '#' + book.series_position : t('seriesNext.readThrough') + item.position}
                </p>
                <h3 className="my-1 font-semibold">
                  {book?.title ?? t('seriesNext.noClearNextVolumeYet')}
                </h3>
                <div className="flex flex-wrap items-center gap-3 text-sm">
                  {book && (
                    <Link
                      className="py-2 font-semibold text-violet-700 dark:text-violet-300"
                      to={
                        book.file_id
                          ? '/library/' + book.id + '/read/' + book.file_id
                          : '/catalog/' + book.id
                      }
                    >
                      {label}
                    </Link>
                  )}
                  {!book && item.following && <span>{t('seriesNext.following')}</span>}
                  {!book && !item.following && data.provider && (
                    <button
                      type="button"
                      className="py-2 font-semibold"
                      disabled={busy}
                      onClick={() => void change(item, false)}
                    >
                      {t('seriesNext.followSeries')}
                    </button>
                  )}
                  <button
                    type="button"
                    className="py-2 underline"
                    disabled={busy}
                    onClick={() => void change(item, true)}
                  >
                    {t('seriesNext.hide')}
                  </button>
                </div>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
