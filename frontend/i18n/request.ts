import { cookies } from 'next/headers';
import { getRequestConfig } from 'next-intl/server';
import {
  DEFAULT_LOCALE,
  LOCALE_COOKIE,
  NAMESPACES,
  isValidLocale,
  type Namespace,
  type SupportedLocale,
} from '@/lib/i18n/locales';

type Messages = Record<string, Record<string, unknown>>;

// Template-literal import so webpack bundles every messages/<locale>/<ns>.json into the build.
// A runtime fs.readFileSync would not survive `output: 'standalone'`, which copies only the
// traced bundle plus .next/static.
async function loadNamespace(locale: string, namespace: Namespace): Promise<Record<string, unknown>> {
  return (await import(`../messages/${locale}/${namespace}.json`)).default;
}

async function loadMessages(locale: SupportedLocale): Promise<Messages> {
  const messages: Messages = {};

  for (const namespace of NAMESPACES) {
    const english = await loadNamespace(DEFAULT_LOCALE, namespace);

    if (locale === DEFAULT_LOCALE) {
      messages[namespace] = english;
      continue;
    }

    try {
      // English underlies every namespace so a key still awaiting translation renders its
      // English text rather than a raw key path.
      messages[namespace] = { ...english, ...(await loadNamespace(locale, namespace)) };
    } catch {
      messages[namespace] = english;
    }
  }

  return messages;
}

// English until someone picks another language: the browser's own language is not used.
async function chosenLocale(): Promise<SupportedLocale> {
  try {
    const locale = (await cookies()).get(LOCALE_COOKIE)?.value;
    return isValidLocale(locale) ? locale : DEFAULT_LOCALE;
  } catch {
    return DEFAULT_LOCALE;
  }
}

export default getRequestConfig(async () => {
  const locale = await chosenLocale();

  return {
    locale,
    messages: await loadMessages(locale),
  };
});
