import { createFlatFilebeatConfig } from './flatFilebeatConfig';

export const useKafkaFilebeatConfig = createFlatFilebeatConfig({
  collectType: 'kafka',
  icon: 'mm-kafka_Kafka',
  sections: [
    {
      form: 'log',
      fixed: true,
      initialEnabled: true,
      title: 'log.integration.kafkaLog',
      description: 'log.integration.kafkaLogDesc',
      fields: [
        { name: 'paths', initial: ['/var/log/kafka/server.log*'], hint: 'log.integration.kafkaLogPathHint', placeholder: '/var/log/kafka/server.log' }
      ]
    }
  ]
});
