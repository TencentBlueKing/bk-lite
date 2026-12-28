import { metricObject, groupByFields } from '../../metricDisplay';
import { statusWithInterfaces } from './networkDisplay';

export const useWanoptConfig = () =>
  metricObject('wanopt', groupByFields('instance_id'), statusWithInterfaces('detailed'), {
    'Wanopt Cisco WAAS SNMP': 'snmp_cisco_waas',
    'Wanopt Exinda SNMP': 'snmp_exinda',
    'Wanopt Venturi SNMP': 'snmp_venturi',
    'Wanopt Riverbed SNMP': 'snmp_riverbed',
    'Wanopt BlueCoat SNMP': 'snmp_bluecoat'
  });
