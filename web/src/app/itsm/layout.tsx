import { notFound } from 'next/navigation';
import { ItsmRuntimeSettingsProvider } from './settings/runtime-settings';

export const dynamic = 'force-dynamic';

export default function ItsmLayout({ children }: { children: React.ReactNode }) {
  if (process.env.ITSP_ENABLED?.trim().toLowerCase() !== 'true') notFound();
  return <ItsmRuntimeSettingsProvider><div className="flex h-full min-h-0 flex-col">{children}</div></ItsmRuntimeSettingsProvider>;
}
