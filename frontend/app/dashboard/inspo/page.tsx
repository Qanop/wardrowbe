'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';
import { BoardPanel } from '@/components/inspo/board-panel';
import { BuyCheckPanel } from '@/components/inspo/buy-check-panel';
import { LookDialog } from '@/components/inspo/look-dialog';
import { NewLooksPanel } from '@/components/inspo/new-looks';
import { WishlistPanel } from '@/components/inspo/wishlist-panel';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';

export default function InspoPage() {
  const t = useTranslations('inspo');
  const [openLook, setOpenLook] = useState<string | null>(null);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{t('title')}</h1>
        <p className="text-muted-foreground">{t('subtitle')}</p>
      </div>
      <Tabs defaultValue="board">
        <TabsList className="h-auto flex-wrap justify-start">
          <TabsTrigger value="board">{t('tabs.board')}</TabsTrigger>
          <TabsTrigger value="newLooks">{t('tabs.newLooks')}</TabsTrigger>
          <TabsTrigger value="wishlist">{t('tabs.wishlist')}</TabsTrigger>
          <TabsTrigger value="buy">{t('tabs.buy')}</TabsTrigger>
        </TabsList>
        <TabsContent value="board" className="pt-4">
          <BoardPanel onOpen={setOpenLook} />
        </TabsContent>
        <TabsContent value="newLooks" className="pt-4">
          <NewLooksPanel />
        </TabsContent>
        <TabsContent value="wishlist" className="pt-4">
          <WishlistPanel onOpen={setOpenLook} />
        </TabsContent>
        <TabsContent value="buy" className="pt-4">
          <BuyCheckPanel />
        </TabsContent>
      </Tabs>
      {openLook && (
        <LookDialog key={openLook} lookId={openLook} onClose={() => setOpenLook(null)} />
      )}
    </div>
  );
}
