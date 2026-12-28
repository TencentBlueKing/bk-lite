import { createFlatFilebeatConfig } from './flatFilebeatConfig';

export const useRabbitmqFilebeatConfig = createFlatFilebeatConfig({
  collectType: 'rabbitmq',
  sections: [
    {
      form: 'log',
      fixed: true,
      initialEnabled: true,
      title: 'log.integration.rabbitmqServerLog',
      description: 'log.integration.rabbitmqServerLogDesc',
      fields: [
        { name: 'paths', initial: ['/var/log/rabbitmq/rabbit@hostname.log'], hint: 'log.integration.rabbitmqLogPathHint', placeholder: '/var/log/rabbitmq/rabbit@hostname.log' }
      ]
    }
  ]
});
