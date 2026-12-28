import { basicObjectConfig } from '../basicObjectConfig';

export const useTomcatConfig = basicObjectConfig('tomcat', {
  'Tomcat-JMX': 'jmx',
  Tomcat: 'middleware',
});
