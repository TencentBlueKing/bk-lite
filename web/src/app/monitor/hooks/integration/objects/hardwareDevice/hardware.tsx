import { metricObject, metricTiles } from '../../metricDisplay';

export const useHardwareConfig = () => metricObject('hardware_server', {}, [
  ...metricTiles(
    { displayType: 'single', width: '15%' },
    'redfish_system_health',
    'redfish_system_power_state',
    'redfish_manager_health',
    'redfish_firmware_info'
  ),
  { indexId: 'redfish_temperature_celsius', displayType: 'lineChart', width: '48%', displayDimension: ['name'] },
  { indexId: 'redfish_power_consumed_watts', displayType: 'lineChart', width: '48%' },
  { indexId: 'redfish_fan_speed', displayType: 'lineChart', width: '48%', displayDimension: ['name'] },
  { indexId: 'redfish_psu_health', displayType: 'table', width: '48%' },
  ...metricTiles(
    { displayType: 'table', width: '48%', height: '240px' },
    'redfish_storage_health',
    'redfish_nic_port_link_up'
  )
], {
  'Hardware Server SNMP General': 'snmp',
  'Hardware Server IPMI': 'ipmi',
  'Hardware Server Redfish': 'redfish'
});
