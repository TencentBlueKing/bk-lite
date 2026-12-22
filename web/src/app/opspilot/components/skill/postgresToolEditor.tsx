'use client';

import { databaseEditor } from './tool-editor/DatabaseEditor';
import { postgres } from '@/app/opspilot/utils/toolConnections/databaseTools';

export type { EditorHandle as PostgresToolEditorHandle } from './tool-editor/InstanceEditor';
export type PostgresInstanceFormValue = ReturnType<typeof postgres.create>;
export type PostgresTestStatus = PostgresInstanceFormValue['testStatus'];
export const parsePostgresToolConfig = postgres.parse;
export default databaseEditor(postgres, (api) => api.testPostgresConnection);
