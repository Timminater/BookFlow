import type { TranslationKey } from '../i18n/translations';
const terminalRequestProcessStatuses = new Set(['completed', 'cancelled', 'failed']);

export interface RequesterLabels {
  requestedBy: string;
  requestedByCount: string;
  unknownRequester: string;
}

/** Keep requester labels consistent without exposing them in reader-facing views. */
export const requesterName = (name: string | null | undefined, unknownRequester: string): string =>
  name?.trim() || unknownRequester;

export const requesterSummary = (
  names: Array<string | null | undefined>,
  labels: RequesterLabels,
): string => {
  if (names.length === 1) {
    return `${labels.requestedBy} ${requesterName(names[0], labels.unknownRequester)}`;
  }
  return labels.requestedByCount.replace('{count}', String(names.length));
};

export const canManageRequestProcess = (
  history: boolean,
  status: string | null | undefined,
): boolean => !history && Boolean(status) && !terminalRequestProcessStatuses.has(status ?? '');

const statusKeys: Record<string, TranslationKey> = {
  pending_approval: 'catalogDetail.request.pending_approval',
  approved: 'catalogDetail.request.approved',
  fulfilled: 'catalogDetail.request.fulfilled',
  rejected: 'catalogDetail.request.rejected',
  cancelled: 'catalogDetail.request.cancelled',
  waiting_for_release: 'requests.waiting',
  needs_attention: 'requests.attention',
  searching: 'interactiveSearch.status.running',
  queued: 'interactiveSearch.status.queued',
  failed: 'interactiveSearch.status.failed',
  completed: 'interactiveSearch.status.completed',
  downloading: 'requestList.downloading',
  importing: 'requestList.importing',
};
export const requestStatusLabel = (state: string, t: (key: TranslationKey) => string): string =>
  Object.hasOwn(statusKeys, state) ? t(statusKeys[state]) : state.replaceAll('_', ' ');

const rejectionLabels: Record<string, TranslationKey> = {
  language_not_allowed: 'searchIssues.languageReason',
  language_mismatch: 'searchIssues.languageReason',
  format_not_allowed: 'searchIssues.formatReason',
  blocked_release: 'profile.blocked',
  title_mismatch: 'profile.wrongTitle',
  protocol_not_allowed: 'profile.wrongProtocol',
  indexer_not_allowed: 'profile.wrongIndexer',
  size_limit_exceeded: 'profile.tooLarge',
  insufficient_seeders: 'profile.tooFew',
  bundle_not_allowed: 'profile.bundle',
  archive_not_allowed: 'profile.archive',
  suspicious_executable: 'profile.unsafe',
  below_minimum_score: 'profile.tooLow',
};
export const rejectionLabel = (reason: string, t: (key: TranslationKey) => string): string =>
  Object.hasOwn(rejectionLabels, reason) ? t(rejectionLabels[reason]) : reason.replaceAll('_', ' ');
