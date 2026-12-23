import { createFlatFilebeatConfig } from './flatFilebeatConfig';

export const useNginxFilebeatConfig = createFlatFilebeatConfig({
  collectType: 'nginx',
  icon: 'mm-nginx_Nginx',
  sections: [
    {
      form: 'access_log',
      module: 'access',
      flat: 'access',
      initialEnabled: true,
      title: 'log.integration.accessLog',
      description: 'log.integration.nginxAccessLogDesc',
      fields: [
        { name: 'paths', initial: ['/var/log/nginx/access.log'], hint: 'log.integration.nginxAccessLogPathHint', placeholder: '/var/log/nginx/access.log' }
      ]
    },
    {
      form: 'error_log',
      module: 'error',
      flat: 'error',
      hideable: true,
      initialEnabled: true,
      title: 'log.integration.errorLog',
      description: 'log.integration.nginxErrorLogDesc',
      fields: [
        { name: 'paths', initial: ['/var/log/nginx/error.log'], hint: 'log.integration.nginxErrorLogPathHint', placeholder: '/var/log/nginx/error.log' }
      ]
    },
    {
      form: 'ingress_controller',
      hideable: true,
      initialEnabled: false,
      title: 'log.integration.ingressControllerLog',
      description: 'log.integration.ingressControllerLogDesc',
      fields: [
        { name: 'paths', initial: [], hint: 'log.integration.nginxIngressLogPathHint', placeholder: '/var/log/nginx/ingress.log' }
      ]
    }
  ]
});
