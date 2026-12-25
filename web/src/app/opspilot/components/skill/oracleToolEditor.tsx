'use client';

import { databaseEditor } from './tool-editor/DatabaseEditor';
import { oracle } from '@/app/opspilot/utils/toolConnections/databaseTools';

export type { EditorHandle as OracleToolEditorHandle } from './tool-editor/InstanceEditor';
export type OracleInstanceFormValue = ReturnType<typeof oracle.create>;
export type OracleTestStatus = OracleInstanceFormValue['testStatus'];
export const parseOracleToolConfig = oracle.parse;
export default databaseEditor(oracle, (api) => api.testOracleConnection);
