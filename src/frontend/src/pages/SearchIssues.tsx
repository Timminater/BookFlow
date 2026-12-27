import { useLanguage } from '../contexts/LanguageContext';
import type { TranslationKey } from '../i18n/translations';
import { withBasePath } from '../utils/basePath';

const readObject = (value?: string | null): Record<string, unknown> => {
  if (!value) return {};
  try {
    const data: unknown = JSON.parse(value);
    if (data && typeof data === 'object' && !Array.isArray(data)) {
      return Object.fromEntries(Object.entries(data));
    }
  } catch {
    // Historical records may be incomplete. Never display raw provider errors.
  }
  return {};
};

const sourceError = (reason: unknown): TranslationKey => {
  switch (reason) {
    case 'no_enabled_sources':
      return 'searchIssues.none';
    case 'SearchEndpointMissingError':
      return 'searchIssues.missing';
    case 'SearchEndpointGoneError':
      return 'searchIssues.gone';
    case 'SearchLayoutError':
      return 'searchIssues.layout';
    case 'Timeout':
    case 'TimeoutError':
      return 'searchIssues.timeout';
    case 'search_superseded':
      return 'searchIssues.stopped';
    default:
      return 'searchIssues.unavailable';
  }
};

export const SearchIssues = ({
  errors,
  code,
}: {
  errors?: string | null;
  code?: string | null;
}) => {
  const { t } = useLanguage();
  const entries = Object.entries(readObject(errors));
  const action = new Map<string, TranslationKey>([
    ['source_already_active', 'searchIssues.busy'],
    ['ambiguous_content', 'searchIssues.ambiguous'],
    ['no_candidates_remaining', 'searchIssues.exhausted'],
    ['storage', 'searchIssues.storage'],
  ]).get(code ?? '');
  const partial = code === 'partial_source_failure';
  if (
    !entries.length &&
    !action &&
    !partial &&
    code !== 'sources_unavailable' &&
    code !== 'no_enabled_sources'
  )
    return null;
  return (
    <div
      role="status"
      className="mt-3 rounded-lg border border-amber-400/40 bg-amber-500/10 px-4 py-3 text-sm text-amber-900 dark:text-amber-200"
    >
      {action && <p>{t(action)}</p>}
      {!action && entries.length === 0 && (
        <p>{t(partial ? 'searchIssues.partial' : 'searchIssues.all')}</p>
      )}
      {entries.map(([key, reason]) => (
        <p key={key}>
          {key === 'direct_download' && <strong>Direct Download · </strong>}
          {key === 'prowlarr' && <strong>Prowlarr · </strong>}
          {key !== 'direct_download' &&
            key !== 'prowlarr' &&
            key !== 'configuration' &&
            key !== 'scheduler' && <strong>{key} · </strong>}
          {t(sourceError(reason))}
        </p>
      ))}
      {entries.some(([, reason]) => reason === 'no_enabled_sources') && (
        <a
          className="mt-1 inline-block font-semibold underline"
          href={withBasePath('/admin/settings?tab=download_sources')}
        >
          {t('searchIssues.settings')}
        </a>
      )}
    </div>
  );
};

export const CandidateEvidence = ({ data }: { data?: string | null }) => {
  const { t } = useLanguage();
  const fields = readObject(data);
  const render = (field: 'format' | 'language') => {
    const source = fields[field + '_source'];
    const label =
      field === 'format' ? t('interactiveSearch.format') : t('interactiveSearch.language');
    let message: TranslationKey;
    switch (source) {
      case 'conflict':
        message = 'searchIssues.conflict';
        break;
      case 'title':
        message = 'searchIssues.inferred';
        break;
      case 'unknown':
        message = 'searchIssues.unknown';
        break;
      case 'mam':
      case 'field':
        message = 'searchIssues.field';
        break;
      default:
        return null;
    }
    return (
      <span>
        {label} · {t(message)}
      </span>
    );
  };
  if (!fields.format_source && !fields.language_source) return null;
  return (
    <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
      {render('language')}
      {render('format')}
    </div>
  );
};
