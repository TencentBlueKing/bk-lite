'use client';

import { databaseEditor } from './tool-editor/DatabaseEditor';
import { mysql } from '@/app/opspilot/utils/toolConnections/databaseTools';

export type { EditorHandle as MysqlToolEditorHandle } from './tool-editor/InstanceEditor';
export type MysqlInstanceFormValue = ReturnType<typeof mysql.create>;
export type MysqlTestStatus = MysqlInstanceFormValue['testStatus'];
export const parseMysqlToolConfig = mysql.parse;
export default databaseEditor(mysql, (api) => api.testMysqlConnection);
