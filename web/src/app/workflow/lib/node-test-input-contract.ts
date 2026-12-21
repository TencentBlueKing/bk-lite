import {
  coerceResolvedInputsForSchema,
  isRuntimeWorkflowInput,
  resolveNodeTestInputs,
  resolveNodeTestReference,
  type DataReferenceOption,
} from './data-references';
import {
  isJobExecutionParamExpression,
  isJobExecutionParamReference,
  isJobExecutionParamValue,
  jobParameterSchemaHasSensitiveValue,
  parseJobExecutionParamBindings,
  type JobExecutionParamBinding,
} from './job-execution-params';
import type { ConductorTask, JsonSchema } from './types';

const NODE_OVERRIDE_PREFIX = '__node_input__';
const WORKFLOW_INPUT_REFERENCE = /\$\{workflow\.input\.([A-Za-z_][A-Za-z0-9_]*)[^}]*}/g;
const JOB_WORKFLOW_INPUT_REFERENCE = /^\$\{workflow\.input\.([^.}]+)/;
const JOB_LITERAL_FIELDS = new Set(['script_content', 'execution_params', 'execution_param_bindings']);

export interface NodeTestInputContract {
  schema: JsonSchema;
  nodeOverrides: Record<string, string>;
  jobParameters?: {
    triggerFields: ReadonlySet<string>;
    blockedReferences: ReadonlySet<string>;
  };
}

function cloneSchema(schema: JsonSchema): JsonSchema {
  return JSON.parse(JSON.stringify(schema)) as JsonSchema;
}

function workflowInputFields(value: unknown, result = new Set<string>()) {
  if (Array.isArray(value)) {
    value.forEach((item) => workflowInputFields(item, result));
    return result;
  }
  if (value && typeof value === 'object') {
    Object.values(value).forEach((item) => workflowInputFields(item, result));
    return result;
  }
  if (typeof value !== 'string') return result;
  for (const match of value.matchAll(WORKFLOW_INPUT_REFERENCE)) result.add(match[1]);
  return result;
}

function hasConfiguredValue(value: unknown) {
  return value !== undefined && value !== null && value !== '' && (!Array.isArray(value) || value.length > 0);
}

function jobTargetSchema(schema: JsonSchema): JsonSchema {
  if (schema['x-target-binding']) {
    return {
      ...schema,
      'x-target-binding': {
        ...schema['x-target-binding'],
        allowedSources: schema['x-target-binding'].allowedSources?.length
          ? schema['x-target-binding'].allowedSources
          : ['node_mgmt', 'job_mgmt'],
      },
    };
  }
  return {
    ...schema,
    'x-widget': 'target-selector',
    'x-target-binding': {
      mode: 'runtime',
      allowedSources: ['node_mgmt', 'job_mgmt'],
      allowedOperatingSystems: ['linux', 'windows'],
      minCount: Math.max(1, schema.minItems || 1),
      maxCount: schema.maxItems || 100,
    },
  };
}

export function buildNodeTestInputContract(
  task: ConductorTask | undefined,
  atomInputSchema: JsonSchema | undefined,
  triggerInputSchema: JsonSchema | undefined,
  references: DataReferenceOption[] = [],
): NodeTestInputContract {
  if (!task || task.type !== 'SIMPLE') return { schema: { type: 'object', properties: {}, required: [], additionalProperties: false }, nodeOverrides: {} };

  const properties: Record<string, JsonSchema> = {};
  const required = new Set<string>();
  const nodeOverrides: Record<string, string> = {};
  const taskInputs = task.inputParameters || {};
  const triggerProperties = triggerInputSchema?.properties || {};
  const isJob = task.name === 'bklite_job_execute';
  const usesJobStyleTargets = isJob || task.name === 'bklite_file_distribute';
  const regularInputFields = workflowInputFields(Object.fromEntries(
    Object.entries(taskInputs).filter(([field]) => !isJob || !JOB_LITERAL_FIELDS.has(field)),
  ));
  const parameterInputFields = new Set<string>();
  const blockedReferences = new Set<string>();
  if (isJob) {
    for (const binding of parseJobExecutionParamBindings(taskInputs.execution_param_bindings) || []) {
      if (binding.kind !== 'reference') continue;
      const { expression } = binding;
      const reference = references.find((item) => item.value === expression);
      const triggerFieldKey = JOB_WORKFLOW_INPUT_REFERENCE.exec(expression)?.[1];
      const triggerField = triggerFieldKey ? triggerProperties[triggerFieldKey] : undefined;
      if (!isJobExecutionParamExpression(expression)
        || (reference && !isJobExecutionParamReference(reference))
        || jobParameterSchemaHasSensitiveValue(triggerField)) {
        blockedReferences.add(expression);
      } else if (triggerFieldKey && !isRuntimeWorkflowInput(triggerFieldKey) && !regularInputFields.has(triggerFieldKey)) {
        parameterInputFields.add(triggerFieldKey);
      }
    }
  }

  for (const field of new Set([...regularInputFields, ...parameterInputFields])) {
    const triggerField = triggerProperties[field];
    if (!triggerField) continue;
    const usedByJobTargets = usesJobStyleTargets
      && workflowInputFields(taskInputs.targets).has(field);
    properties[field] = usedByJobTargets ? jobTargetSchema(cloneSchema(triggerField)) : cloneSchema(triggerField);
    required.add(field);
  }

  for (const field of atomInputSchema?.required || []) {
    const configured = taskInputs[field];
    const referencedWorkflowFields = isJob && JOB_LITERAL_FIELDS.has(field) ? [] : [...workflowInputFields(configured)];
    const referencesMissingTriggerField = referencedWorkflowFields.length > 0
      && referencedWorkflowFields.every((key) => !triggerProperties[key]);
    const jobTargetsNeedConfirmation = usesJobStyleTargets
      && field === 'targets'
      && Array.isArray(configured)
      && configured.every((item) => typeof item === 'string');
    if (hasConfiguredValue(configured) && !referencesMissingTriggerField && !jobTargetsNeedConfirmation) continue;
    const fieldSchema = atomInputSchema?.properties?.[field];
    if (!fieldSchema) continue;
    const testField = `${NODE_OVERRIDE_PREFIX}${field}`;
    properties[testField] = usesJobStyleTargets && field === 'targets'
      ? jobTargetSchema(cloneSchema(fieldSchema))
      : cloneSchema(fieldSchema);
    nodeOverrides[testField] = field;
    required.add(testField);
  }

  return {
    schema: {
      type: 'object',
      properties,
      required: [...required],
      additionalProperties: false,
    },
    nodeOverrides,
    jobParameters: isJob ? { triggerFields: parameterInputFields, blockedReferences } : undefined,
  };
}

export function materializeNodeTestInputs(
  contract: NodeTestInputContract,
  taskInputs: Record<string, unknown>,
  testInputs: Record<string, unknown>,
  nodeOutputs: Record<string, unknown>,
  atomInputSchema?: JsonSchema,
) {
  const syntheticFields = new Set(Object.keys(contract.nodeOverrides));
  const workflowFields = new Set(Object.keys(contract.schema.properties || {}).filter((key) => !syntheticFields.has(key)));
  const workflowInputs = Object.fromEntries(Object.entries(testInputs).filter(([key]) => workflowFields.has(key)));
  const jobParameters = contract.jobParameters;
  const entries = Object.entries(taskInputs);
  const resolvable = jobParameters ? Object.fromEntries(entries.filter(([field]) => !JOB_LITERAL_FIELDS.has(field))) : taskInputs;
  const resolved = resolveNodeTestInputs(resolvable, workflowInputs, nodeOutputs);
  const nodeInputs = coerceResolvedInputsForSchema(resolved.value, atomInputSchema);
  const unresolved = new Set(resolved.unresolved);
  if (jobParameters) {
    Object.assign(nodeInputs, Object.fromEntries(entries.filter(([field]) => JOB_LITERAL_FIELDS.has(field))));
    const bindings = parseJobExecutionParamBindings(taskInputs.execution_param_bindings);
    if (bindings) {
      nodeInputs.execution_param_bindings = bindings.map<JobExecutionParamBinding>((binding) => {
        if (binding.kind === 'literal') return binding;
        const { expression } = binding;
        if (!jobParameters.blockedReferences.has(expression)) {
          const resolved = resolveNodeTestReference(expression, workflowInputs, nodeOutputs);
          if (resolved.kind === 'runtime') return binding;
          if (resolved.kind !== 'missing' && isJobExecutionParamValue(resolved.value)) {
            if (resolved.kind === 'workflow') return binding;
            const literal: JobExecutionParamBinding = { kind: 'literal', value: resolved.value };
            if (binding.name) literal.name = binding.name;
            if (typeof binding.is_modified === 'boolean') literal.is_modified = binding.is_modified;
            return literal;
          }
        }
        unresolved.add(expression);
        return binding;
      });
    }
  }
  for (const [testField, nodeField] of Object.entries(contract.nodeOverrides)) {
    if (testInputs[testField] !== undefined) nodeInputs[nodeField] = testInputs[testField];
  }
  return { workflowInputs, nodeInputs, unresolved: [...unresolved] };
}
