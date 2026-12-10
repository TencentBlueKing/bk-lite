export type WidgetType = 'stats' | 'services' | 'todo' | 'tickets' | 'trend' | 'announcements' | 'quick' | 'recents' | 'favorites';
export interface PortalWidget { type: WidgetType; width: 6 | 12 }
export interface PortalLayout { title: string; subtitle: string; background: string; widgets: PortalWidget[] }
export interface PortalTicket { id: number; sn: string; title: string; status: string; created_at: string; node?: string; assignees?: string[] }
export interface PortalDashboard {
  stats: { total: number; todo: number; active: number; finished: number };
  tickets: PortalTicket[]; todo: PortalTicket[];
  trend: { date: string; created: number; finished: number }[];
  announcements: { id: number; title: string; content: string; created_at: string }[];
  can_view_tickets?: boolean;
}
