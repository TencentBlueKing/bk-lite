'use client';

import { databaseEditor } from './tool-editor/DatabaseEditor';
import { mssql } from '@/app/opspilot/utils/toolConnections/databaseTools';

export type { EditorHandle as MssqlToolEditorHandle } from './tool-editor/InstanceEditor';
export type MssqlInstanceFormValue = ReturnType<typeof mssql.create>;
export type MssqlTestStatus = MssqlInstanceFormValue['testStatus'];
export const parseMssqlToolConfig = mssql.parse;
export default databaseEditor(mssql, (api) => api.testMssqlConnection);
