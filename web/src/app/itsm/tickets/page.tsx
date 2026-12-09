import { TicketWorkbench } from '../components/ticket-workbench';

const STATUS_KEYS = ['new', 'processing', 'suspended', 'finished', 'terminated', 'cancelled'];

export default async function TicketsPage({ searchParams }: { searchParams: Promise<{ tab?: string; restore?: string; status?: string }> }) {
  const { tab, restore, status } = await searchParams;
  const initialTab = ['all', 'mine', 'created', 'following', 'history'].includes(tab || '') ? tab : 'all';
  const initialStatus = (status || '').split(',').map(item => item.trim()).filter(item => STATUS_KEYS.includes(item)).join(',');
  return <TicketWorkbench key={`${initialTab}:${initialStatus}`} initialTab={initialTab} initialStatus={initialStatus} restoreView={restore === '1'} />;
}
