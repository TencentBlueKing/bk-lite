import type { ComponentType } from 'react';
import type { IncidentTableDataItem } from '@/app/alarm/types/incidents';

interface IncidentCollaborationExtensionProps {
  incidentPk: string;
  incidentDetail?: IncidentTableDataItem;
  refreshVersion: number;
}

export const IncidentCollaborationExtension:
  | ComponentType<IncidentCollaborationExtensionProps>
  | null = null;
export const INCIDENT_COLLABORATION_SIDEBAR_WIDTH_CLASS = 'w-full lg:w-[300px]';
