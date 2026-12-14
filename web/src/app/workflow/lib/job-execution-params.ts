import { z } from 'zod';

import type { DataReferenceOption } from './data-references';
import type { JsonSchema } from './types';

export const MAX_JOB_EXECUTION_PARAMS = 50;
export const MASKED_TEMPLATE_DEFAULT = '******';

const parameterValueSchema = z.union([
  z.string(), z.number(), z.boolean(), z.array(z.json()), z.record(z.string(), z.json()),
]);

type JobExecutionParamValue = z.infer<typeof parameterValueSchema>;

const templateFields = {
  name: z.string().min(1).max(128).optional(),
  is_modified: z.boolean().optional(),
};

const bindingsSchema = z.array(z.discriminatedUnion('kind', [
  z.object({ kind: z.literal('literal'), value: z.custom<JobExecutionParamValue>(isJobExecutionParamValue), ...templateFields }),
  z.object({ kind: z.literal('reference'), expression: z.string(), ...templateFields }),
]));

export type JobExecutionParamBinding = z.infer<typeof bindingsSchema>[number];

export function parseJobExecutionParamBindings(value: unknown): JobExecutionParamBinding[] | undefined {
  return bindingsSchema.safeParse(value).data;
}

export function readJobExecutionParamBindings(inputs: Record<string, unknown>): JobExecutionParamBinding[] {
  const bindings = parseJobExecutionParamBindings(inputs.execution_param_bindings);
  if (bindings) return bindings;
  const legacy = inputs.execution_params;
  const values = Array.isArray(legacy)
    ? legacy.filter((item) => typeof item === 'string' || typeof item === 'number').map(String)
    : String(legacy ?? '').split(/\s+/).filter(Boolean);
  return values.map((value) => ({ kind: 'literal', value }));
}

const parameterTypes = new Set(['string', 'number', 'integer', 'boolean', 'array', 'object']);
const parameterExpression = /^\$\{[\p{L}\p{N}_-]+(?:\.[\p{L}\p{N}_-]+)+\}$/u;

export function isJobExecutionParamExpression(expression: string): boolean {
  return expression.endsWith('}') && parameterExpression.test(expression);
}

export function isJobExecutionParamValue(value: unknown): value is JobExecutionParamValue {
  return parameterValueSchema.safeParse(value).success;
}

export function jobParameterSchemaHasSensitiveValue(schema: JsonSchema | undefined): boolean {
  return Boolean(schema && (
    schema.sensitive
    || Object.values(schema.properties || {}).some(jobParameterSchemaHasSensitiveValue)
    || jobParameterSchemaHasSensitiveValue(schema.items)
    || (typeof schema.additionalProperties === 'object' && jobParameterSchemaHasSensitiveValue(schema.additionalProperties))
  ));
}

export function templateBindingForParam(
  name: string,
  binding: JobExecutionParamBinding | null,
): JobExecutionParamBinding | null {
  if (!binding || !name) return null;
  if (binding.kind === 'literal' && binding.value === MASKED_TEMPLATE_DEFAULT) return null;
  return { ...binding, name, is_modified: true };
}

export function isJobExecutionParamReference(reference: DataReferenceOption): boolean {
  return Boolean(reference.type && parameterTypes.has(reference.type))
    && !reference.sensitive && !jobParameterSchemaHasSensitiveValue(reference.schema)
    && isJobExecutionParamExpression(reference.value);
}
