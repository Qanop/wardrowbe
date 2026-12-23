import { DEFAULT_LOCALE as GENERATED_DEFAULT_LOCALE, SUPPORTED_LOCALES } from '@/lib/generated/locales';

export { SUPPORTED_LOCALES };

export type SupportedLocale = (typeof SUPPORTED_LOCALES)[number];

export const DEFAULT_LOCALE: SupportedLocale = GENERATED_DEFAULT_LOCALE;

export const LOCALE_COOKIE = 'NEXT_LOCALE';

export const LOCALE_COOKIE_MAX_AGE = 60 * 60 * 24 * 365;

// Keyed by SupportedLocale so tsc fails when a code in backend/app/data/locales.json has no entry.
export const LOCALE_METADATA: Record<SupportedLocale, { name: string; nativeName: string; dir: 'ltr' | 'rtl' }> = {
  en: { name: 'English', nativeName: 'English', dir: 'ltr' },
  'zh-CN': { name: 'Chinese (Simplified)', nativeName: '中文简体', dir: 'ltr' },
  'zh-TW': { name: 'Chinese (Traditional)', nativeName: '中文繁體', dir: 'ltr' },
  ko: { name: 'Korean', nativeName: '한국어', dir: 'ltr' },
  ja: { name: 'Japanese', nativeName: '日本語', dir: 'ltr' },
  fr: { name: 'French', nativeName: 'Français', dir: 'ltr' },
  de: { name: 'German', nativeName: 'Deutsch', dir: 'ltr' },
  it: { name: 'Italian', nativeName: 'Italiano', dir: 'ltr' },
};

export const NAMESPACES = [
  'common',
  'nav',
  'auth',
  'onboarding',
  'dashboard',
  'wardrobe',
  'suggest',
  'plan',
  'sheet',
  'history',
  'settings',
  'family',
  'notifications',
  'analytics',
  'learning',
  'style',
  'inspo',
  'pairings',
  'outfits',
  'constants',
  'errors',
] as const;

export type Namespace = (typeof NAMESPACES)[number];

export function isValidLocale(locale: string | undefined | null): locale is SupportedLocale {
  return !!locale && (SUPPORTED_LOCALES as readonly string[]).includes(locale);
}

// The last NEXT_LOCALE wins because that is the one the server's cookie parser keeps.
export function readLocaleCookie(): SupportedLocale | undefined {
  const prefix = `${LOCALE_COOKIE}=`;
  const value = document.cookie
    .split('; ')
    .filter((part) => part.startsWith(prefix))
    .pop()
    ?.slice(prefix.length);
  return isValidLocale(value) ? value : undefined;
}
