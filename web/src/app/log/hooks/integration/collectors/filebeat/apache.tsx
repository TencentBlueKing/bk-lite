import { createFlatFilebeatConfig } from './flatFilebeatConfig';

export const useFilebeatConfig = createFlatFilebeatConfig({
  collectType: 'apache',
  icon: 'mm-apache_Apache',
  sections: [
    {
      form: 'access_log',
      module: 'access',
      flat: 'access',
      initialEnabled: true,
      title: 'log.integration.accessLog',
      description: 'log.integration.accessLogDesc',
      fields: [
        { name: 'paths', initial: ['/var/log/apache2/access.log'], hint: 'log.integration.logPathHint', placeholder: '/var/log/apache2/access.log' }
      ]
    },
    {
      form: 'error_log',
      module: 'error',
      flat: 'error',
      hideable: true,
      initialEnabled: true,
      title: 'log.integration.errorLog',
      description: 'log.integration.errorLogDesc',
      fields: [
        { name: 'paths', initial: ['/var/log/apache2/error.log'], hint: 'log.integration.apacheErrorLogPathHint', placeholder: '/var/log/apache2/error.log' }
      ]
    }
  ]
});
