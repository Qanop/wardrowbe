import { useLocale } from 'next-intl';
import { PREFERENCE_DEFAULTS } from '@/lib/generated/preference-defaults';
import { usePreferences } from '@/lib/hooks/use-preferences';

export const CURRENCIES = [
  'AUD', 'CAD', 'CHF', 'CNY', 'CZK', 'DKK', 'EUR', 'GBP', 'INR', 'JPY', 'KRW', 'NOK', 'PLN', 'SEK', 'TWD', 'USD',
];

export function currencyLabel(currency: string, locale: string): string {
  const name = new Intl.DisplayNames([locale], { type: 'currency' }).of(currency);
  return name && name !== currency ? `${currency} - ${name}` : currency;
}

// Amounts in the currency from Settings. Nothing is converted: the setting only names the
// currency the prices were typed in.
export function useFormatPrice(): (amount: number | string) => string {
  const locale = useLocale();
  const { data: preferences } = usePreferences();
  const currency = preferences?.currency || PREFERENCE_DEFAULTS.currency;
  const format = new Intl.NumberFormat(locale, { style: 'currency', currency });
  return (amount) => format.format(Number(amount));
}
