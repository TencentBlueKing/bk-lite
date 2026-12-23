import { basicObjectConfig } from '../basicObjectConfig';

export const useRabbitMQConfig = basicObjectConfig('rabbitmq', {
  RabbitMQ: 'middleware',
  'RabbitMQ-Exporter': 'exporter',
});
