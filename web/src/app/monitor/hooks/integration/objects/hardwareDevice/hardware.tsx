import { metricDisplay } from '../../metricDisplay';

export const useHardwareConfig = () => {
  return {
    instance_type: 'hardware_server',
    dashboardDisplay: metricDisplay([
      { indexId: 'redfish_system_health', displayType: 'single', width: '15%' },
      { indexId: 'redfish_system_power_state', displayType: 'single', width: '15%' },
      { indexId: 'redfish_manager_health', displayType: 'single', width: '15%' },
      { indexId: 'redfish_firmware_info', displayType: 'single', width: '15%' },
      { indexId: 'redfish_temperature_celsius', displayType: 'lineChart', width: '48%', displayDimension: ['name'] },
      { indexId: 'redfish_power_consumed_watts', displayType: 'lineChart', width: '48%' },
      { indexId: 'redfish_fan_speed', displayType: 'lineChart', width: '48%', displayDimension: ['name'] },
      { indexId: 'redfish_psu_health', displayType: 'table', width: '48%' },
      { indexId: 'redfish_storage_health', displayType: 'table', width: '48%', height: '240px' },
      { indexId: 'redfish_nic_port_link_up', displayType: 'table', width: '48%', height: '240px' }
    ]),
    groupIds: {},
    collectTypes: {
      'Hardware Server SNMP General': 'snmp',
      'Hardware Server IPMI': 'ipmi',
      'Hardware Server Redfish': 'redfish',
    },
  };
};
