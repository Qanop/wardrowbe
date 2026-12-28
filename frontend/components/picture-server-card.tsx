'use client';

import { useState, type ReactNode } from 'react';
import { AlarmClock, ImagePlus, Loader2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { SetOnServerBadge } from '@/components/server-ai-endpoint';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { translateCode, useDescribeError, type ErrorTranslator } from '@/lib/errors';
import { useServerDefaults, useTestPictureServer } from '@/lib/hooks/use-preferences';
import type { PictureServer } from '@/lib/types';

const WEB_ADDRESS = /^\s*https?:\/\/[^\s/]/i;

/** The user's own ComfyUI. `children` is where the page puts its save button. */
export function PictureServerCard({
  value,
  onChange,
  children,
}: {
  value: PictureServer | null;
  onChange: (value: PictureServer | null) => void;
  children?: ReactNode;
}) {
  const t = useTranslations('settings.pictureServer');
  const ta = useTranslations('settings.aiEndpoints');
  const te = useTranslations('errors') as unknown as ErrorTranslator;
  const describeError = useDescribeError();
  const { data: defaults } = useServerDefaults();
  const test = useTestPictureServer();
  const [typing, setTyping] = useState(false);

  const change = (next: PictureServer | null) => {
    test.reset();
    onChange(next);
  };
  const invalid = value !== null && !WEB_ADDRESS.test(value.url);
  const fallback = defaults?.picture_server ?? null;
  // The address from the server's environment is shown, but only the environment changes it.
  const locked = !value && !typing && fallback !== null;
  const waking = test.isPending && !!test.variables.wake;
  const result = test.data;
  const failure = test.error
    ? describeError(test.error, ta('testFailed'))
    : result?.status === 'error'
      ? (translateCode(result.error_code, undefined, te) ?? ta('testFailed'))
      : null;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ImagePlus className="h-5 w-5" />
          {t('title')}
        </CardTitle>
        <CardDescription>{t('description')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <Label htmlFor="picture-server">{t('address')}</Label>
            {locked && <SetOnServerBadge />}
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <Input
              id="picture-server"
              type={locked ? 'text' : 'url'}
              inputMode="url"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={500}
              disabled={locked}
              value={locked ? fallback : (value?.url ?? '')}
              onChange={(e) => {
                // Emptying the field to type another address must not lock it.
                setTyping(true);
                change(
                  e.target.value
                    ? { url: e.target.value, shares_gpu: value?.shares_gpu ?? false }
                    : null
                );
              }}
              placeholder="http://192.0.2.10:8188"
              aria-invalid={invalid}
              aria-describedby="picture-server-hint"
            />
            <Button
              variant="outline"
              className="shrink-0"
              onClick={() => test.mutate({ server: value })}
              disabled={test.isPending || invalid || (!value && !fallback)}
            >
              {test.isPending && !waking && <Loader2 className="h-4 w-4 animate-spin mr-2" />}
              {ta('testConnection')}
            </Button>
            {locked && defaults?.can_wake && (
              <Button
                variant="outline"
                className="shrink-0"
                onClick={() => test.mutate({ wake: true })}
                disabled={test.isPending}
              >
                {waking ? (
                  <Loader2 className="h-4 w-4 animate-spin mr-2" />
                ) : (
                  <AlarmClock className="h-4 w-4 mr-2" aria-hidden="true" />
                )}
                {t('wake')}
              </Button>
            )}
          </div>
          <p
            id="picture-server-hint"
            className={`text-xs ${invalid ? 'text-destructive' : 'text-muted-foreground'}`}
          >
            {invalid && t('addressInvalid')}
            {!value && defaults && !fallback && t('notSetUp')}
            {!value && fallback && (locked ? t('setOnServerHint') : t('emptyUsesServer', { host: fallback }))}
          </p>
          {fallback && (
            <Button
              variant="link"
              size="sm"
              className="h-auto p-0"
              onClick={() => {
                setTyping(locked);
                change(null);
              }}
            >
              {locked ? t('useOwn') : t('useServer')}
            </Button>
          )}
        </div>

        {value && (
          <div className="flex items-center justify-between gap-4">
            <div className="space-y-0.5">
              <Label htmlFor="picture-server-gpu">{t('sharesGpu')}</Label>
              <p id="picture-server-gpu-hint" className="text-xs text-muted-foreground">
                {t('sharesGpuHint')}
              </p>
            </div>
            <Switch
              id="picture-server-gpu"
              aria-describedby="picture-server-gpu-hint"
              checked={value.shares_gpu}
              onCheckedChange={(shares_gpu) => onChange({ ...value, shares_gpu })}
            />
          </div>
        )}

        <div role="status" className="text-sm break-words empty:hidden">
          {waking && <p className="text-muted-foreground">{t('waking')}</p>}
          {failure && <p className="text-destructive">{failure}</p>}
          {result?.status === 'connected' && (
            <>
              <p className="text-green-700 dark:text-green-400">
                {t('connected', { version: result.version ?? '' })}
              </p>
              {result.devices?.map((device) => (
                <p key={device} className="text-xs text-muted-foreground">
                  {device}
                </p>
              ))}
              {!!result.missing?.length && (
                <p className="text-destructive">
                  {t('missing', { names: result.missing.join(', ') })}
                </p>
              )}
            </>
          )}
        </div>
        {children}
      </CardContent>
    </Card>
  );
}
