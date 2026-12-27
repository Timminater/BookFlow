import { useCallback, useState } from 'react';
import { Link } from 'react-router-dom';

import { ModalDialog } from '../components/shared/ModalDialog';
import { useLanguage } from '../contexts/LanguageContext';
import { useDependencyEffect } from '../hooks/useMountEffect';
import { v1Api } from '../services/v1Api';
import type {
  V1ReleaseProfile,
  V1ReleaseProfileConfig,
  V1ReleaseProfilePreview,
} from '../types/v1';
import { rejectionLabel } from './requestsPresentation';

type ProfileDraft = Pick<V1ReleaseProfile, 'name' | 'is_default' | 'is_active' | 'config'> & {
  id?: number;
};

const csv = (value: string): string[] =>
  value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);
const scoreMap = (value: string): Record<string, number> =>
  Object.fromEntries(
    value
      .split(',')
      .map((part) => part.trim())
      .filter(Boolean)
      .map((part) => {
        const [key, raw] = part.split(':');
        return [key.trim(), Number(raw) || 0];
      }),
  );
const scoreText = (value: Record<string, number>): string =>
  Object.entries(value)
    .map(([key, score]) => `${key}:${score}`)
    .join(', ');

function ProfileChoices({
  label,
  choices,
  value,
  onChange,
}: {
  label: string;
  choices: string[];
  value: string[];
  onChange: (items: string[]) => void;
}) {
  const { t } = useLanguage();
  const extra = value.filter((item) => !choices.includes(item));
  return (
    <fieldset className="min-w-0 space-y-2">
      <legend className="font-medium">
        {label} · {value.join(', ') || (label === t('profile.formats') ? '—' : t('profile.any'))}
      </legend>
      <div className="flex flex-wrap gap-2">
        {choices.map((option) => (
          <label
            key={option}
            className="flex cursor-pointer items-center gap-1 rounded-md border border-(--border-muted) px-2 py-2 uppercase has-checked:bg-violet-500/10"
          >
            <input
              type="checkbox"
              checked={value.includes(option)}
              onChange={(event) =>
                onChange(
                  event.target.checked
                    ? [...value, option]
                    : value.filter((item) => item !== option),
                )
              }
            />
            {option}
          </label>
        ))}
      </div>
      <details open={extra.length > 0}>
        <summary className="cursor-pointer text-xs opacity-80">{t('profile.more')}</summary>
        <input
          className="mt-2 w-full rounded border border-(--border-muted) bg-transparent px-3 py-2"
          aria-label={label + ' · ' + t('profile.more')}
          defaultValue={extra.join(', ')}
          onChange={(event) =>
            onChange([
              ...new Set([
                ...value.filter((item) => choices.includes(item)),
                ...csv(event.target.value).filter((item) => !choices.includes(item)),
              ]),
            ])
          }
        />
      </details>
    </fieldset>
  );
}

const blankConfig = (): V1ReleaseProfileConfig => ({
  allowed_formats: ['epub'],
  allowed_languages: [],
  allowed_protocols: [],
  allowed_indexers: [],
  min_seeders: 0,
  max_size_bytes: null,
  allow_bundles: false,
  allow_archives: false,
  minimum_automatic_score: 0,
  score_weights: {},
  term_scores: {},
  indexer_priorities: {},
});
const blankProfile = (): ProfileDraft => ({
  name: '',
  is_default: false,
  is_active: true,
  config: blankConfig(),
});
const messageFor = (caught: unknown, fallback: string): string =>
  caught instanceof Error ? caught.message : fallback;

export const ReleaseProfilesPage = ({
  onShowToast,
}: {
  onShowToast: (message: string, type: 'success' | 'error' | 'info') => void;
}) => {
  const { t } = useLanguage();
  const [saving, setSaving] = useState(false);
  const [profiles, setProfiles] = useState<V1ReleaseProfile[]>([]);
  const [editing, setEditing] = useState<ProfileDraft | null>(null);
  const [preview, setPreview] = useState<V1ReleaseProfilePreview | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setProfiles((await v1Api.adminReleaseProfiles()).items);
      setError(null);
    } catch (caught) {
      setError(messageFor(caught, t('profile.error')));
    }
  }, [t]);
  useDependencyEffect(() => {
    void load();
  }, [load]);

  const setConfig = (update: Partial<V1ReleaseProfileConfig>) => {
    setPreview(null);
    setEditing((current) =>
      current ? { ...current, config: { ...current.config, ...update } } : current,
    );
  };
  const save = async () => {
    if (!editing || saving || !editing.name.trim() || !editing.config.allowed_formats.length)
      return;
    setSaving(true);
    const body = {
      name: editing.name.trim(),
      is_default: editing.is_default,
      is_active: editing.is_active,
      config: editing.config,
    };
    try {
      if (editing.id) await v1Api.updateReleaseProfile(editing.id, body);
      else await v1Api.createReleaseProfile(body);
      setEditing(null);
      setPreview(null);
      await load();
      onShowToast(t('profile.saved'), 'success');
    } catch (caught) {
      setError(messageFor(caught, t('profile.error')));
    } finally {
      setSaving(false);
    }
  };
  const deleteProfile = (profile: V1ReleaseProfile) => {
    // oxlint-disable-next-line no-alert -- deleting a profile is destructive
    if (!window.confirm(t('profile.confirm', { name: profile.name }))) return;
    void v1Api
      .deleteReleaseProfile(profile.id)
      .then(load)
      .catch((caught: unknown) => setError(messageFor(caught, t('profile.error'))));
  };

  return (
    <section className="mx-auto max-w-5xl pb-16">
      <Link to="/admin/settings" className="text-sm text-violet-700 dark:text-violet-300">
        ← {t('header.adminSettings')}
      </Link>
      <div className="mt-4 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold">{t('nav.releaseProfiles')}</h1>
          <p className="mt-2 text-sm opacity-65">{t('profile.info')}</p>
        </div>
        <button
          type="button"
          className="rounded-md bg-violet-600 px-3 py-2 text-sm font-medium text-white"
          onClick={() => {
            setPreview(null);
            setError(null);
            setEditing(blankProfile());
          }}
        >
          {t('profile.add')}
        </button>
      </div>
      {error && (
        <p className="mt-5 rounded border border-red-400/35 bg-red-500/10 p-3 text-sm text-red-800 dark:text-red-200">
          {error}
        </p>
      )}
      <div className="mt-6 grid gap-4 md:grid-cols-2">
        {profiles.map((profile) => (
          <article key={profile.id} className="rounded-xl border border-(--border-muted) p-4">
            <div className="flex justify-between gap-3">
              <h2 className="font-semibold">{profile.name}</h2>
              {profile.is_default && (
                <span className="text-xs text-violet-700 dark:text-violet-200">
                  {t('catalogDetail.requestDefault')}
                </span>
              )}
            </div>
            <p className="mt-2 text-sm opacity-65">
              {t('profile.formats')} · {profile.config.allowed_formats.join(', ') || 'EPUB'} ·{' '}
              {t('profile.minimum')} {profile.config.minimum_automatic_score}
            </p>
            <div className="mt-4 flex gap-3 text-sm">
              <button
                type="button"
                className="underline"
                onClick={() => {
                  setPreview(null);
                  setError(null);
                  setEditing({
                    id: profile.id,
                    name: profile.name,
                    is_default: profile.is_default,
                    is_active: profile.is_active,
                    config: profile.config,
                  });
                }}
              >
                {t('profile.change')}
              </button>
              <button
                type="button"
                className="text-red-800 underline dark:text-red-200"
                onClick={() => deleteProfile(profile)}
              >
                {t('profile.delete')}
              </button>
            </div>
          </article>
        ))}
      </div>
      {profiles.length === 0 && (
        <p className="mt-6 rounded-xl border border-dashed border-(--border-muted) p-6 text-sm opacity-65">
          {t('profile.create')}
        </p>
      )}
      {editing && (
        <ModalDialog busy={saving} labelledBy="profile-title" onDismiss={() => setEditing(null)}>
          <form
            className="w-full min-w-0 p-5 wrap-anywhere"
            onSubmit={(event) => {
              event.preventDefault();
              void save();
            }}
          >
            <div className="flex items-center justify-between gap-4">
              <h2 id="profile-title" className="text-xl font-semibold">
                {t(editing.id ? 'profile.edit' : 'profile.add')}
              </h2>
              <button
                type="button"
                disabled={saving}
                aria-label={t('common.close')}
                onClick={() => setEditing(null)}
              >
                ×
              </button>
            </div>
            <label className="mt-5 block text-sm">
              {t('profile.name')}
              <input
                className="mt-1 w-full rounded border border-(--border-muted) bg-transparent px-3 py-2"
                required
                value={editing.name}
                onChange={(event) => setEditing({ ...editing, name: event.target.value })}
              />
            </label>

            <p className="mt-3 text-sm opacity-75">{t('profile.hint')}</p>
            <div className="mt-4 space-y-4 text-sm">
              <ProfileChoices
                label={t('profile.formats')}
                choices={['epub', 'kepub', 'pdf', 'mobi', 'azw3']}
                value={editing.config.allowed_formats}
                onChange={(allowed_formats) => setConfig({ allowed_formats })}
              />
              {!editing.config.allowed_formats.length && (
                <p role="alert" className="text-red-800 dark:text-red-200">
                  {t('profile.noFormat')}
                </p>
              )}
              <ProfileChoices
                label={t('profile.languages')}
                choices={['nl', 'en', 'de', 'fr', 'es']}
                value={editing.config.allowed_languages}
                onChange={(allowed_languages) => setConfig({ allowed_languages })}
              />
              <ProfileChoices
                label={t('profile.protocols')}
                choices={['direct', 'torrent', 'usenet']}
                value={editing.config.allowed_protocols}
                onChange={(allowed_protocols) => setConfig({ allowed_protocols })}
              />
              <label className="text-sm">
                {t('profile.limit')}
                <input
                  type="number"
                  min="0"
                  step="any"
                  placeholder={t('profile.unlimited')}
                  className="mt-1 w-full rounded border border-(--border-muted) bg-transparent px-3 py-2"
                  defaultValue={
                    editing.config.max_size_bytes === null
                      ? ''
                      : editing.config.max_size_bytes / (1024 * 1024)
                  }
                  onChange={(event) =>
                    setConfig({
                      max_size_bytes: event.target.value
                        ? Math.round(Number(event.target.value) * 1024 * 1024)
                        : null,
                    })
                  }
                />
              </label>
            </div>
            <details className="mt-4 rounded-lg border border-(--border-muted) p-3 text-sm">
              <summary className="cursor-pointer font-semibold">{t('profile.advanced')}</summary>
              <div className="mt-3 grid gap-3">
                <label className="text-sm">
                  {t('profile.indexers')}
                  <input
                    className="mt-1 w-full rounded border border-(--border-muted) bg-transparent px-3 py-2"
                    defaultValue={editing.config.allowed_indexers.join(', ')}
                    onChange={(event) => setConfig({ allowed_indexers: csv(event.target.value) })}
                  />
                </label>
                <label className="text-sm">
                  {t('profile.minimum')}
                  <input
                    type="number"
                    className="mt-1 w-full rounded border border-(--border-muted) bg-transparent px-3 py-2"
                    value={editing.config.minimum_automatic_score}
                    onChange={(event) =>
                      setConfig({ minimum_automatic_score: Number(event.target.value) })
                    }
                  />
                </label>
                <label className="text-sm">
                  {t('profile.seeders')}
                  <input
                    type="number"
                    min="0"
                    className="mt-1 w-full rounded border border-(--border-muted) bg-transparent px-3 py-2"
                    value={editing.config.min_seeders}
                    onChange={(event) =>
                      setConfig({
                        min_seeders: Number(event.target.value) || 0,
                      })
                    }
                  />
                </label>
                <label className="text-sm">
                  {t('profile.scoreTerms')}
                  <input
                    className="mt-1 w-full rounded border border-(--border-muted) bg-transparent px-3 py-2"
                    defaultValue={scoreText(editing.config.term_scores)}
                    onChange={(event) => setConfig({ term_scores: scoreMap(event.target.value) })}
                  />
                </label>
                <label className="text-sm">
                  {t('profile.scoreWeights')}
                  <input
                    className="mt-1 w-full rounded border border-(--border-muted) bg-transparent px-3 py-2"
                    defaultValue={scoreText(editing.config.score_weights)}
                    onChange={(event) => setConfig({ score_weights: scoreMap(event.target.value) })}
                  />
                </label>
                <label className="text-sm">
                  {t('profile.priorities')}
                  <input
                    className="mt-1 w-full rounded border border-(--border-muted) bg-transparent px-3 py-2"
                    defaultValue={scoreText(editing.config.indexer_priorities)}
                    onChange={(event) =>
                      setConfig({ indexer_priorities: scoreMap(event.target.value) })
                    }
                  />
                </label>
              </div>
            </details>
            <label className="mt-4 flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={editing.is_default}
                onChange={(event) => setEditing({ ...editing, is_default: event.target.checked })}
              />{' '}
              {t('profile.default')}
            </label>
            <label className="mt-2 flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={editing.is_active}
                onChange={(event) => setEditing({ ...editing, is_active: event.target.checked })}
              />{' '}
              {t('requestList.active')}
            </label>
            <label className="mt-2 flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={editing.config.allow_bundles}
                onChange={(event) => setConfig({ allow_bundles: event.target.checked })}
              />{' '}
              {t('profile.bundles')}
            </label>
            <label className="mt-2 flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={editing.config.allow_archives}
                onChange={(event) => setConfig({ allow_archives: event.target.checked })}
              />{' '}
              {t('profile.archives')}
            </label>
            {error && (
              <p className="mt-3 text-sm text-red-800 dark:text-red-200" role="alert">
                {error}
              </p>
            )}
            <div className="mt-5 flex flex-wrap gap-3">
              <button
                type="submit"
                disabled={saving || !editing.name.trim() || !editing.config.allowed_formats.length}
                className="rounded bg-violet-600 px-4 py-2 text-sm font-medium text-white"
              >
                {t('profile.save')}
              </button>
              <button
                type="button"
                className="rounded border border-(--border-muted) px-4 py-2 text-sm"
                onClick={() =>
                  void v1Api
                    .previewReleaseProfile(editing.config, {
                      source: 'profile-preview',
                      title: 'Preview release',
                      format: editing.config.allowed_formats[0] ?? 'epub',
                      protocol: editing.config.allowed_protocols[0] ?? 'direct',
                      language: editing.config.allowed_languages[0],
                      seeders: editing.config.min_seeders,
                    })
                    .then(setPreview)
                    .catch((caught: unknown) => setError(messageFor(caught, t('profile.error'))))
                }
              >
                {t('profile.preview')}
              </button>
            </div>
            {preview && (
              <p className="mt-4 rounded bg-(--bg-soft) p-3 text-sm">
                Score {preview.evaluation.total_score} ·{' '}
                {preview.evaluation.automatic_eligible
                  ? t('profile.accept')
                  : `${t('profile.skip')} · ${preview.evaluation.reject_reasons.map((reason) => rejectionLabel(reason, t)).join(', ')}`}
              </p>
            )}
          </form>
        </ModalDialog>
      )}
    </section>
  );
};
