import { metricObject, groupByFields } from '../../metricDisplay';
import { trafficWithInterfaces } from './networkDisplay';

export const useConsoleServerConfig = () =>
  metricObject('console_server', groupByFields('instance_id'), trafficWithInterfaces(), {
    'ConsoleServer Opengear SNMP': 'snmp_opengear',
    'ConsoleServer WTI SNMP': 'snmp_wti',
    'ConsoleServer Avocent ACS SNMP': 'snmp_avocent',
    'ConsoleServer Perle IOLAN SNMP': 'snmp_perle',
    'ConsoleServer Raritan SX SNMP': 'snmp_raritan',
    'ConsoleServer Lantronix SLC SNMP': 'snmp_lantronix'
  });
