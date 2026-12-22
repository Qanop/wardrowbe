'use client';

import { SheetEditor } from '@/components/sheet/sheet-editor';
import { Skeleton } from '@/components/ui/skeleton';
import { useUserProfile, useUserToday } from '@/lib/hooks/use-user';

export default function SheetPage() {
  const { data: profile } = useUserProfile();
  const today = useUserToday()();

  // The saved sheet belongs to one user, so nothing is shown before it is known who that is.
  if (!profile) return <Skeleton className="h-96 w-full" />;
  return <SheetEditor key={profile.id} userId={profile.id} today={today} />;
}
