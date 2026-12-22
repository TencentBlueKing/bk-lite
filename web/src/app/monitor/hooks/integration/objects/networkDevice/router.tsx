import { metricDisplay, interfaceTable } from '../../metricDisplay';

export const useRouterConfig = () => {
  return {
    instance_type: 'router',
    dashboardDisplay: metricDisplay([
      { indexId: 'device_cpu_usage', displayType: 'single', width: '24%' },
      { indexId: 'device_memory_usage', displayType: 'single', width: '24%' },
      { indexId: 'device_total_incoming_traffic', displayType: 'single', width: '24%' },
      { indexId: 'device_total_outgoing_traffic', displayType: 'single', width: '24%' },
      { indexId: 'snmp_uptime', displayType: 'lineChart', width: '49%' },
      { indexId: 'device_temperature_celsius', displayType: 'lineChart', width: '49%', displayDimension: ['descr'] },
      interfaceTable('detailed')
    ]),
    groupIds: {
      list: ['instance_id'],
      default: ['instance_id']
    },
    collectTypes: {
      'Router SNMP General': 'snmp',
      'Router Cisco SNMP': 'snmp_cisco_router',
      'Router Cisco IOS-XR SNMP': 'snmp_cisco_iosxr',
      'Router Juniper MX SNMP': 'snmp_juniper_mx',
      'Router Huawei AR SNMP': 'snmp_huawei_ar',
      'Router Huawei ATN SNMP': 'snmp_huawei_atn',
      'Router Huawei NE SNMP': 'snmp_huawei_ne',
      'Router InHand Networks SNMP': 'snmp_inhand_router',
      'Router Vyatta SNMP': 'snmp_vyatta',
      'Router Ubiquiti EdgeRouter SNMP': 'snmp_edgerouter',
      'Router NetModule SNMP': 'snmp_netmodule',
      'Router MultiTech SNMP': 'snmp_multitech',
      'Router CloudGenix SNMP': 'snmp_cloudgenix',
      'Router Avici SNMP': 'snmp_avici',
      'Router Unisphere SNMP': 'snmp_unisphere',
      'Router 6WIND VSR SNMP': 'snmp_6wind',
      'Router NetElastic SNMP': 'snmp_netelastic',
      'Router Robustel SNMP': 'snmp_robustel',
      'Router Milesight SNMP': 'snmp_milesight',
      'Router GE MDS Orbit SNMP': 'snmp_ge_mds',
      'Router MikroTik SNMP': 'snmp_mikrotik_router',
      'Router Sierra Wireless SNMP': 'snmp_sierrawireless',
      'Router NEC SNMP': 'snmp_nec',
      'Router DrayTek SNMP': 'snmp_draytek',
      'Router Adtran SNMP': 'snmp_adtran',
      'Router LANCOM SNMP': 'snmp_lancom',
      'Router Cradlepoint SNMP': 'snmp_cradlepoint',
      'Router Teltonika SNMP': 'snmp_teltonika',
      'Router Digi SNMP': 'snmp_digi',
      'Router Digi TransPort SNMP': 'snmp_digi_transport',
      'Router Versa SNMP': 'snmp_versa',
      'Router Viprinet SNMP': 'snmp_viprinet',
      'Router OneAccess SNMP': 'snmp_oneaccess',
      'Router Harbour SNMP': 'snmp_harbour',
      'Router Aethra SNMP': 'snmp_aethra',
      'Router VeloCloud SNMP': 'snmp_velocloud',
      'Router Viptela SNMP': 'snmp_viptela',
      'Router Yamaha SNMP': 'snmp_yamaha_router',
      'Router Benu SNMP': 'snmp_benu',
      'Router Peplink SNMP': 'snmp_peplink',
      'Router RACOM RipEX SNMP': 'snmp_racom_ripex',
      'Router Advantech SNMP': 'snmp_advantech_router',
      'Router Nokia SNMP': 'snmp_nokia_router',
      'Router FireBrick SNMP': 'snmp_firebrick',
      'Router Ericsson IPOS SNMP': 'snmp_ericsson_router',
      'Router Flow NetFlow': 'netflow',
      'Router Flow sFlow': 'sflow'
    }
  };
};
