import { merakiObject } from './merakiDisplay';

export const useMerakiApplianceConfig = () => merakiObject(
  'meraki_appliance_vpn_peer_reachable',
  'meraki_appliance_vpn_avg_latency_ms',
  'meraki_appliance_utilization_percent'
);
