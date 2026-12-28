import { metricDisplay, interfaceTable } from '../../metricDisplay';

export const useBastionHostConfig = () => {
  return {
    instance_type: 'bastion_host',
    dashboardDisplay: metricDisplay([
      { indexId: 'ipmi_chassis_power_state', displayType: 'single', width: '15%' },
      { indexId: 'ipmi_fan_speed_rpm', displayType: 'lineChart', width: '40%' },
      { indexId: 'ipmi_temperature_celsius', displayType: 'lineChart', width: '40%' },
      interfaceTable('detailed')
    ]),
    groupIds: {},
    collectTypes: {
      'Bastion Host SNMP General': 'snmp'
    }
  };
};
