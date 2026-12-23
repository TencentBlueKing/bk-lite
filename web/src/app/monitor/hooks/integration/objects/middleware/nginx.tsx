import { basicObjectConfig } from '../basicObjectConfig';

export const useNginxConfig = basicObjectConfig('nginx', {
  'Nginx-Exporter': 'exporter',
  Nginx: 'middleware',
});
