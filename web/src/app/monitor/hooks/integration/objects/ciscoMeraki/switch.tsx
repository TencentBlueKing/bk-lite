import { merakiObject } from './merakiDisplay';

export const useMerakiSwitchConfig = () => merakiObject(
  'meraki_switch_port_enabled',
  'meraki_switch_port_poe_enabled'
);
