import type { UiLanguage } from '../../i18n/translations';
import type { SettingsField, SettingsGroup, SettingsTab } from '../../types/settings';

type LocalizedText = { en: string; nl: string };

const TAB_NAMES: Record<string, LocalizedText> = {
  general: { en: 'General', nl: 'Algemeen' },
  discovery: { en: 'Release discovery', nl: 'Releases zoeken' },
  downloads: { en: 'Downloads', nl: 'Downloads' },
  security: { en: 'Security', nl: 'Beveiliging' },
  users: { en: 'Users', nl: 'Gebruikers' },
  notifications: { en: 'Notifications', nl: 'Meldingen' },
  network: { en: 'Network', nl: 'Netwerk' },
  bestseller: { en: 'Trending books', nl: 'Trending boeken' },
  advanced: { en: 'Advanced', nl: 'Geavanceerd' },
  download_sources: { en: 'Download sources', nl: 'Downloadbronnen' },
  cloudflare_bypass: { en: 'Cloudflare bypass', nl: 'Cloudflare-omzeiling' },
  mirrors: { en: 'Mirrors', nl: 'Mirrors' },
  prowlarr_clients: { en: 'Download clients', nl: 'Downloadclients' },
  kobo: { en: 'Kobo', nl: 'Kobo' },
};

const GROUP_NAMES: Record<string, LocalizedText> = {
  direct_download: { en: 'Direct download', nl: 'Direct downloaden' },
  metadata_providers: { en: 'Metadata providers', nl: 'Metadatabronnen' },
};

const SECTION_NAMES: Record<string, LocalizedText> = {
  'Release Sources': { en: 'Release sources', nl: 'Releasebronnen' },
  'Metadata Providers': { en: 'Metadata providers', nl: 'Metadatabronnen' },
  'Download Clients': { en: 'Download clients', nl: 'Downloadclients' },
};

const FIELD_LABELS: Record<string, LocalizedText> = {
  open_users_tab: { en: 'Manage users', nl: 'Gebruikers beheren' },
  builtin_admin_requirement: {
    en: 'Create a local administrator with a password to enable local sign-in.',
    nl: 'Maak een lokale beheerder met een wachtwoord om lokaal inloggen in te schakelen.',
  },
  oidc_admin_requirement: {
    en: 'A local administrator is required before enabling OIDC.',
    nl: 'Maak een lokale beheerder voordat je OIDC inschakelt.',
  },
  PROWLARR_API_KEY: { en: 'Prowlarr API key', nl: 'API-sleutel voor Prowlarr' },
  PROWLARR_URL: { en: 'Prowlarr URL', nl: 'Prowlarr-adres' },
  PROWLARR_ENABLED: { en: 'Enable Prowlarr', nl: 'Prowlarr inschakelen' },
  DIRECT_DOWNLOAD_ENABLED: { en: 'Enable direct downloads', nl: 'Direct downloaden inschakelen' },
  test_connection: { en: 'Test connection', nl: 'Verbinding testen' },
  test_prowlarr: { en: 'Test Prowlarr', nl: 'Prowlarr testen' },

  AUTH_METHOD: { en: 'Authentication method', nl: 'Aanmeldmethode' },
  METADATA_PROVIDER: { en: 'Metadata source', nl: 'Zoekbron voor boekgegevens' },
  HARDCOVER_ENABLED: { en: 'Enable Hardcover', nl: 'Hardcover inschakelen' },
  GOOGLEBOOKS_ENABLED: { en: 'Enable Google Books', nl: 'Google Books inschakelen' },
  OPENLIBRARY_ENABLED: { en: 'Enable Open Library', nl: 'Open Library inschakelen' },
  HARDCOVER_API_KEY: { en: 'Hardcover API key', nl: 'API-sleutel voor Hardcover' },
  GOOGLEBOOKS_API_KEY: { en: 'Google Books API key', nl: 'API-sleutel voor Google Books' },
  ONBOARDING_RELEASE_SOURCES: { en: 'Sources to configure', nl: 'In te stellen downloadbronnen' },

  DEFAULT_UI_LANGUAGE: { en: 'Default interface language', nl: 'Standaard interfacetaal' },
  _THEME: { en: 'Theme', nl: 'Thema' },
  DEFAULT_SEARCH_FILTERS: { en: 'Default search filters', nl: 'Standaard zoekfilters' },
  SUPPORTED_FORMATS: { en: 'Supported book formats', nl: 'Ondersteunde boekformaten' },
  BOOK_LANGUAGE: { en: 'Default book languages', nl: 'Standaard boektalen' },
  BESTSELLER_ENABLED: { en: 'Enable trending books', nl: 'Trending boeken inschakelen' },
  BESTSELLER_CHECK_INTERVAL_HOURS: {
    en: 'Check interval (hours)',
    nl: 'Controle-interval (uren)',
  },
};

const FIELD_DESCRIPTIONS: Record<string, LocalizedText> = {
  open_users_tab: {
    en: 'Configure local accounts and administrator access.',
    nl: 'Beheer lokale accounts en beheerdersrechten.',
  },
  OPENLIBRARY_ENABLED: {
    en: 'Search for titles using Open Library.',
    nl: 'Zoek boekgegevens bij Open Library.',
  },
  GOOGLEBOOKS_ENABLED: {
    en: 'Search for titles using Google Books.',
    nl: 'Zoek boekgegevens bij Google Books.',
  },
  HARDCOVER_ENABLED: {
    en: 'Search for titles using Hardcover.',
    nl: 'Zoek boekgegevens bij Hardcover.',
  },

  AUTH_METHOD: {
    en: 'Choose how users sign in to BookFlow.',
    nl: 'Kies hoe gebruikers zich bij BookFlow aanmelden.',
  },
  ONBOARDING_RELEASE_SOURCES: {
    en: 'You can also configure sources later in settings.',
    nl: 'Je kunt downloadbronnen ook later bij de instellingen toevoegen.',
  },
  METADATA_PROVIDER: {
    en: 'Choose where to search for book details.',
    nl: 'Kies waar BookFlow naar boekgegevens zoekt.',
  },

  DEFAULT_UI_LANGUAGE: {
    en: 'Language assigned to new users. Existing users keep their personal preference.',
    nl: 'Taal die nieuwe gebruikers standaard krijgen. Bestaande gebruikers behouden hun persoonlijke voorkeur.',
  },
  _THEME: {
    en: 'Choose your preferred colour scheme.',
    nl: 'Kies het gewenste kleurenschema.',
  },
  SUPPORTED_FORMATS: {
    en: 'Book formats included in search results. ZIP and RAR archives are extracted automatically.',
    nl: 'Boekformaten die in zoekresultaten worden opgenomen. ZIP- en RAR-archieven worden automatisch uitgepakt.',
  },
  BOOK_LANGUAGE: {
    en: 'Default language filter for searches.',
    nl: 'Standaard taalfilter voor zoekopdrachten.',
  },
  BESTSELLER_ENABLED: {
    en: 'Automatically update the Dutch Bestseller 60 lists and show them under Trending.',
    nl: 'Werk de Nederlandse Bestseller 60-lijsten automatisch bij en toon ze onder Trending.',
  },
  BESTSELLER_CHECK_INTERVAL_HOURS: {
    en: 'How often BookFlow checks whether a new Bestseller 60 week is available.',
    nl: 'Hoe vaak BookFlow controleert of een nieuwe Bestseller 60-week beschikbaar is.',
  },
};

const textFor = (text: LocalizedText, language: UiLanguage): string => text[language];

export const localizeSettingsTabName = (
  tab: Pick<SettingsTab, 'name' | 'displayName'>,
  language: UiLanguage,
): string => textFor(TAB_NAMES[tab.name] ?? { en: tab.displayName, nl: tab.displayName }, language);

export const localizeSettingsGroupName = (
  group: Pick<SettingsGroup, 'name' | 'displayName'>,
  language: UiLanguage,
): string =>
  textFor(GROUP_NAMES[group.name] ?? { en: group.displayName, nl: group.displayName }, language);

export const localizeSettingsSection = (label: string, language: UiLanguage): string =>
  textFor(SECTION_NAMES[label] ?? { en: label, nl: label }, language);

export const localizeSettingsField = (
  field: SettingsField,
  language: UiLanguage,
): SettingsField => {
  if (field.type === 'HeadingField') {
    if (language === 'nl') {
      const headings: Record<string, [string, string]> = {
        metadata_heading: [
          'Boekgegevens',
          'Kies een zoekbron. Je kunt later meer bronnen instellen.',
        ],
        hardcover_setup_heading: [
          'Hardcover instellen',
          'Vraag een gratis sleutel aan bij Hardcover.',
        ],
        googlebooks_setup_heading: ['Google Books instellen', 'Vraag een sleutel aan bij Google.'],
        release_sources_heading: ['Downloadbronnen', 'Kies de bronnen die je nu wilt instellen.'],
      };
      const heading = headings[field.key];
      if (heading) return { ...field, title: heading[0], description: heading[1] };
    }
    if (field.key === 'search_defaults_heading') {
      return {
        ...field,
        title: language === 'nl' ? 'Standaard zoekfilters' : 'Default search filters',
        description:
          language === 'nl'
            ? 'Standaardfilters voor zoekopdrachten. Deze kunnen via geavanceerd zoeken worden aangepast.'
            : 'Default filters applied to searches. These can be changed with advanced search.',
      };
    }
    return field;
  }

  const label = FIELD_LABELS[field.key]?.[language] ?? field.label;
  const description = FIELD_DESCRIPTIONS[field.key]?.[language] ?? field.description;
  if (field.type === 'SelectField' && language === 'nl' && field.key === 'AUTH_METHOD') {
    const methods: Record<string, string> = {
      none: 'Zonder aanmelding',
      builtin: 'Lokale accounts',
      proxy: 'Via de proxy',
      cwa: 'Calibre-Web-database',
    };
    return {
      ...field,
      label,
      description,
      options: field.options.map((option) => ({
        ...option,
        label: methods[option.value] ?? option.label,
      })),
    };
  }
  if (field.type === 'SelectField' && language === 'nl' && field.key === 'METADATA_PROVIDER') {
    const info: Record<string, string> = {
      hardcover: 'Boekgegevens, beoordelingen en series. Gratis API-sleutel nodig.',
      googlebooks: 'Boekgegevens van Google. Gratis API-sleutel nodig.',
      openlibrary: 'Bibliotheekcatalogus van Internet Archive. Geen sleutel nodig.',
    };
    return {
      ...field,
      label,
      description,
      options: field.options.map((option) => ({
        ...option,
        label: option.label.replace('(Recommended)', '(aanbevolen)'),
        description: info[option.value],
      })),
    };
  }
  if (field.type === 'SelectField' && field.key === '_THEME') {
    const themeLabels: Record<string, LocalizedText> = {
      light: { en: 'Light', nl: 'Licht' },
      dark: { en: 'Dark', nl: 'Donker' },
      auto: { en: 'Auto (system)', nl: 'Automatisch (systeem)' },
    };
    return {
      ...field,
      label,
      description,
      options: field.options.map((option) => ({
        ...option,
        label: themeLabels[option.value]?.[language] ?? option.label,
      })),
    };
  }
  if (field.type === 'MultiSelectField' && field.key === 'BOOK_LANGUAGE' && language === 'nl') {
    const commonLanguageNames: Record<string, string> = {
      en: 'Engels',
      nl: 'Nederlands',
      de: 'Duits',
      fr: 'Frans',
      es: 'Spaans',
      it: 'Italiaans',
      pt: 'Portugees',
      sv: 'Zweeds',
      da: 'Deens',
      no: 'Noors',
      fi: 'Fins',
      pl: 'Pools',
      cs: 'Tsjechisch',
      uk: 'Oekraïens',
      ru: 'Russisch',
      zh: 'Chinees',
      ja: 'Japans',
      ko: 'Koreaans',
      ar: 'Arabisch',
      tr: 'Turks',
    };
    return {
      ...field,
      label,
      description,
      options: field.options.map((option) => ({
        ...option,
        label: commonLanguageNames[option.value] ?? option.label,
      })),
    };
  }
  return { ...field, label, description };
};

export const localizeSettingsTab = (tab: SettingsTab, language: UiLanguage): SettingsTab => ({
  ...tab,
  displayName: localizeSettingsTabName(tab, language),
  fields: tab.fields.map((field) => localizeSettingsField(field, language)),
});
