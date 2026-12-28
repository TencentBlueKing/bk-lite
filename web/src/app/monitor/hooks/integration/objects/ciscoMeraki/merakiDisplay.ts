import { metricObject, metricTiles } from '../../metricDisplay';

export const merakiObject = (...ids: string[]) =>
  metricObject('cisco_meraki', {}, metricTiles({ displayType: 'single', width: '24%' }, ...ids), {
    'Cisco Meraki': 'http'
  });
