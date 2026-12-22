import { metricDisplay, interfaceTable } from '../../metricDisplay';

export const useVoiceGatewayConfig = () => {
  return {
    instance_type: 'voice_gateway',
    dashboardDisplay: metricDisplay([
      { indexId: 'snmp_uptime', displayType: 'lineChart', width: '40%' },
      { indexId: 'device_total_incoming_traffic', displayType: 'lineChart', width: '30%' },
      { indexId: 'device_total_outgoing_traffic', displayType: 'lineChart', width: '30%' },
      interfaceTable('traffic')
    ]),
    groupIds: {
      list: ['instance_id'],
      default: ['instance_id']
    },
    collectTypes: {
      'VoiceGateway AudioCodes SNMP': 'snmp_audiocodes',
      'VoiceGateway Fortinet FortiVoice SNMP': 'snmp_fortivoice',
      'VoiceGateway Ribbon SNMP': 'snmp_ribbon',
      'VoiceGateway Acme Packet SNMP': 'snmp_acmepacket',
      'VoiceGateway Patton SNMP': 'snmp_patton',
      'VoiceGateway Innovaphone SNMP': 'snmp_innovaphone',
      'VoiceGateway Mitel SNMP': 'snmp_mitel',
      'VoiceGateway Snom SNMP': 'snmp_snom',
      'VoiceGateway Polycom SNMP': 'snmp_polycom',
      'VoiceGateway Yeastar SNMP': 'snmp_yeastar',
      'VoiceGateway Switchvox SNMP': 'snmp_switchvox',
      'VoiceGateway Zenitel SNMP': 'snmp_zenitel',
      'VoiceGateway MetaSwitch SNMP': 'snmp_metaswitch',
      'VoiceGateway Sangoma Vega SNMP': 'snmp_sangoma',
      'VoiceGateway AddPac SNMP': 'snmp_addpac',
      'VoiceGateway Dialogic SNMP': 'snmp_dialogic'
    }
  };
};
