'use client';

import { useTranslations } from 'next-intl';
import { ColorsPanel } from '@/components/style/colors-panel';
import { DeclutterPanel } from '@/components/style/declutter-panel';
import { MirrorPanel } from '@/components/style/mirror-panel';
import { ReviewPanel } from '@/components/style/review-panel';
import { Skeleton } from '@/components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { useAiUiEnabled } from '@/lib/hooks/use-features';

export default function StylePage() {
  const t = useTranslations('style');
  // Only the mirror needs AI; the colour quiz and the wardrobe review work without it.
  const aiUiEnabled = useAiUiEnabled();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{t('title')}</h1>
        <p className="text-muted-foreground">{t('subtitle')}</p>
      </div>
      {aiUiEnabled === undefined ? (
        <Skeleton className="h-96 w-full" />
      ) : (
        <Tabs defaultValue={aiUiEnabled ? 'mirror' : 'colors'}>
          <TabsList>
            {aiUiEnabled && <TabsTrigger value="mirror">{t('tabs.mirror')}</TabsTrigger>}
            <TabsTrigger value="colors">{t('tabs.colors')}</TabsTrigger>
            <TabsTrigger value="review">{t('tabs.review')}</TabsTrigger>
          </TabsList>
          {aiUiEnabled && (
            <TabsContent value="mirror">
              <MirrorPanel />
            </TabsContent>
          )}
          <TabsContent value="colors">
            <ColorsPanel />
          </TabsContent>
          <TabsContent value="review" className="space-y-6">
            <ReviewPanel />
            <DeclutterPanel />
          </TabsContent>
        </Tabs>
      )}
    </div>
  );
}
