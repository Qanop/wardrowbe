'use client';

import { Lock } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import type { ServerDefaults } from '@/lib/hooks/use-preferences';

export function SetOnServerBadge() {
  const t = useTranslations('settings.aiEndpoints');
  return (
    <Badge variant="secondary" className="gap-1">
      <Lock className="h-3 w-3" aria-hidden />
      {t('setOnServer')}
    </Badge>
  );
}

/** The AI from the server's environment, filled in but locked: only the environment changes it. */
export function ServerAIEndpoint({ ai }: { ai: NonNullable<ServerDefaults['ai']> }) {
  const t = useTranslations('settings.aiEndpoints');
  const fields = [
    ['url', ai.host],
    ['visionModel', ai.vision_model],
    ['textModel', ai.text_model],
  ] as const;

  return (
    <div className="space-y-3 rounded-lg border bg-muted/30 p-4">
      <SetOnServerBadge />
      <div className="grid gap-3 sm:grid-cols-2">
        {fields.map(([name, value]) => (
          <div key={name} className="space-y-1 first:sm:col-span-2">
            <Label htmlFor={`server-ai-${name}`} className="text-xs">
              {t(`fields.${name}`)}
            </Label>
            <Input id={`server-ai-${name}`} value={value} disabled className="h-8" />
          </div>
        ))}
      </div>
      <p className="text-xs text-muted-foreground">{t('setOnServerHint')}</p>
    </div>
  );
}
