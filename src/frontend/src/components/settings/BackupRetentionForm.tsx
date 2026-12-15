import { useState } from 'react';
import type { FormEvent } from 'react';

import { useLanguage } from '../../contexts/LanguageContext';
import { useMountEffect } from '../../hooks/useMountEffect';
import { v1Api } from '../../services/v1Api';

export const BackupRetentionForm = () => {
  const { t } = useLanguage();
  const [values, setValues] = useState<{ daily: string; weekly: string } | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState<'admin.retentionSaved' | 'admin.retentionFailed' | null>(
    null,
  );

  useMountEffect(() => {
    let active = true;
    void v1Api
      .backupRetention()
      .then(({ daily_count, weekly_count }) => {
        if (active) setValues({ daily: String(daily_count), weekly: String(weekly_count) });
      })
      .catch(() => {
        if (active) setLoadError(true);
      });
    return () => {
      active = false;
    };
  });

  if (!values) {
    return (
      <p className="mt-4 text-sm opacity-65" role={loadError ? 'alert' : 'status'}>
        {t(loadError ? 'admin.retentionLoadFailed' : 'admin.retentionLoading')}
      </p>
    );
  }

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const daily = Number(values.daily);
    const weekly = Number(values.weekly);
    if (![daily, weekly].every((count) => Number.isSafeInteger(count) && count >= 0)) {
      setResult('admin.retentionFailed');
      return;
    }

    setSaving(true);
    setResult(null);
    try {
      const { daily_count, weekly_count } = await v1Api.saveBackupRetention({
        daily_count: daily,
        weekly_count: weekly,
      });
      setValues({ daily: String(daily_count), weekly: String(weekly_count) });
      setResult('admin.retentionSaved');
    } catch {
      setResult('admin.retentionFailed');
    } finally {
      setSaving(false);
    }
  };

  return (
    <form
      className="mt-4 border-t border-(--border-muted) pt-4"
      onSubmit={(event) => void save(event)}
    >
      <fieldset disabled={saving}>
        <legend className="font-medium">{t('admin.retentionTitle')}</legend>
        <p className="mt-1 text-sm opacity-65">{t('admin.retentionHelp')}</p>
        <div className="mt-3 flex flex-wrap items-end gap-3">
          {(['daily', 'weekly'] as const).map((field) => (
            <label key={field} className="grid gap-1 text-sm">
              {t(field === 'daily' ? 'admin.retentionDaily' : 'admin.retentionWeekly')}
              <input
                type="number"
                required
                min={0}
                step={1}
                max={Number.MAX_SAFE_INTEGER}
                value={values[field]}
                className="w-full max-w-36 rounded-md border border-(--border-muted) bg-(--bg) px-3 py-2"
                onChange={(event) => {
                  setValues({ ...values, [field]: event.target.value });
                  setResult(null);
                }}
              />
            </label>
          ))}
          <button
            type="submit"
            className="rounded-md border border-(--border-muted) px-3 py-2 text-sm font-medium disabled:opacity-50"
          >
            {t('admin.retentionSave')}
          </button>
        </div>
      </fieldset>
      {result && (
        <p className="mt-2 text-sm" role={result === 'admin.retentionFailed' ? 'alert' : 'status'}>
          {t(result)}
        </p>
      )}
    </form>
  );
};
