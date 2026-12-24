import assert from 'node:assert/strict';
import test from 'node:test';

import {
  asRecordList,
  dockCollapsedStorageKey,
  fillUrlTemplate,
  formatSessionTime,
  isPersistedPlatformSession,
  isPlatformMode,
  lastSessionStorageKey,
  mapPlatformApplications,
  mergePlatformCurrentApp,
  PLATFORM_DOCK_CHAT_MIN_WIDTH,
  PLATFORM_DOCK_CHAT_WIDTH,
  PLATFORM_DOCK_MAX_VIEWPORT_RATIO,
  PLATFORM_HISTORY_RAIL_DOCK,
  clampPlatformDockChatWidth,
  nextPlatformDockChatWidth,
  platformDockInsetWidth,
  platformHistoryRailDockWidth,
  readPlatformWebchatWidth,
  resolvePlatformWebchatWidthUrl,
  shouldShowPlatformLauncher,
  DEFAULT_FAB_POSITION,
  FAB_SIZE,
  clampFabPosition,
  fabPositionStorageKey,
  moveFabPosition,
  readFabPosition,
  shouldTreatAsFabDrag,
  writeFabPosition,
  mapPlatformMessages,
  mapPlatformSessions,
  readDockCollapsed,
  removePlatformSession,
  resolvePlatformSelection,
  sessionTitleFromUserContent,
  shouldFetchPlatformMessages,
  shouldRefreshPlatformSessions,
  unwrapPlatformPayload,
  WEBCHAT_APPS_CHANGED_EVENT,
  writeDockCollapsed,
} from '../../packages/webchat-core/src/platform';
import { assembleAguiHistoryParts, isSilentCustomEvent } from '../../packages/webchat-core/src/aguiHistoryText';
import { normalizeWebChatConfig } from '../../packages/webchat-core/src/config';

const platform = {
  applicationsUrl: 'https://host.test/skill_channel/platform/',
  sessionsUrl: 'https://host.test/conversations/?channel_id={channelId}',
  messagesUrl: 'https://host.test/messages/?session_id={sessionId}',
  chatUrlTemplate: 'https://host.test/skill_channel/{channelId}/chat/',
};

test('platform mode wins over top-level sseUrl when the contract is complete', () => {
  assert.equal(isPlatformMode({ platform, sseUrl: 'https://bot.test/chat' }), true);
  assert.equal(isPlatformMode({ sseUrl: 'https://bot.test/chat' }), false);
  assert.equal(
    isPlatformMode({
      platform: { ...platform, chatUrlTemplate: '' },
    }),
    false
  );
});

test('normalizeWebChatConfig keeps the named platform contract', () => {
  const normalized = normalizeWebChatConfig({
    sseUrl: 'https://legacy.test/chat',
    platform,
  });

  assert.equal(normalized.sseUrl, 'https://legacy.test/chat');
  assert.deepEqual(normalized.platform, platform);
});

test('fills host URL templates without baking console paths into webchat', () => {
  assert.equal(
    fillUrlTemplate(platform.chatUrlTemplate, { channelId: 12 }),
    'https://host.test/skill_channel/12/chat/'
  );
  assert.equal(
    fillUrlTemplate(platform.sessionsUrl, { channelId: 12 }),
    'https://host.test/conversations/?channel_id=12'
  );
  assert.equal(
    fillUrlTemplate(platform.messagesUrl, { sessionId: 'session_1' }),
    'https://host.test/messages/?session_id=session_1'
  );
});

test('unwraps gateway envelopes and paginated lists', () => {
  assert.deepEqual(
    unwrapPlatformPayload({ result: true, data: [{ id: 1 }] }),
    [{ id: 1 }]
  );
  assert.deepEqual(asRecordList({ results: [{ id: 1 }] }), [{ id: 1 }]);
  assert.deepEqual(asRecordList({ items: [{ id: 2 }] }), [{ id: 2 }]);
  assert.deepEqual(asRecordList({ messages: [{ id: 3 }] }), [{ id: 3 }]);
});

test('session history envelope maps bubbles without turning usage into a message', () => {
  const unwrapped = unwrapPlatformPayload({
    result: true,
    data: {
      messages: [{ id: 1, conversation_role: 'user', conversation_content: 'hello' }],
      llm_context_usage: {
        packet_tokens: 80,
        input_working_tokens: 6800,
        window_tokens: 8000,
        compaction_threshold_tokens: 5100,
        compacted: false,
        segments: [],
      },
    },
  });
  const messages = mapPlatformMessages(asRecordList(unwrapped));
  assert.equal(messages.length, 1);
  assert.equal(messages[0].content, 'hello');
});

test('reopens feedback on its saved answer only', () => {
  const messages = mapPlatformMessages([
    { id: 50, conversation_role: 'user', conversation_content: '问题', feedback: 'like' },
    { id: 51, conversation_role: 'assistant', conversation_content: '回答', feedback: 'dislike', feedback_detail: { reason: 'inaccurate', comment: '阈值不对' } },
    { id: 52, conversation_role: 'assistant', conversation_content: '回答', feedback: null },
  ]);
  assert.deepEqual(messages[1].feedbackDetail, { reasons: ['inaccurate'], comment: '阈值不对' });
  assert.deepEqual(messages.map(msg => [msg.persistedMessageId, msg.feedback]), [
    [undefined, undefined], [51, 'dislike'], [52, null],
  ]);
});

test('maps published platform skill channels and restores last selection', () => {
  const apps = mapPlatformApplications([
    {
      id: 2,
      skill_id: 20,
      app_name: '配置检查',
      skill_name: 'cfg-skill',
      guide: '你好\n[查看日志]',
      channel_type: 'platform',
    },
    {
      id: 1,
      skill_id: 10,
      skill_name: 'K8s RCA',
      channel_type: 'platform',
    },
    {
      id: 3,
      skill_id: 30,
      name: '我来测试的',
      skill_name: '智能体A',
      channel_type: 'platform',
    },
    {
      id: 4,
      skill_id: 40,
      name: '我来测试的',
      skill_name: '智能体B',
      channel_type: 'platform',
    },
  ]);
  const sessions = mapPlatformSessions([
    { session_id: 's-new', title: '最新', created_at: '2026-08-18T00:00:00Z' },
    { session_id: 's-old', title: '更早' },
  ]);

  assert.deepEqual(apps[0], {
    id: '2',
    name: '配置检查（cfg-skill）',
    channelId: '2',
    skillId: '20',
    skillName: 'cfg-skill',
    guide: '你好\n[查看日志]',
    enableConversationHistory: true,
  });
  assert.deepEqual(apps[1], {
    id: '1',
    name: 'K8s RCA',
    channelId: '1',
    skillId: '10',
    skillName: 'K8s RCA',
    enableConversationHistory: true,
  });
  assert.equal(apps[2].name, '我来测试的（智能体A）');
  assert.equal(apps[3].name, '我来测试的（智能体B）');
  assert.equal(sessions[0].updatedAt, '2026-08-18T00:00:00Z');
  assert.equal(sessions[1].updatedAt, undefined);
  assert.equal(lastSessionStorageKey('webchat:platform', 'alice', '7'), 'webchat:platform:alice:7');
  assert.deepEqual(
    resolvePlatformSelection(apps, sessions, { appId: '1', sessionId: 's-old' }),
    { app: apps[1], sessionId: 's-old' }
  );
  assert.deepEqual(
    resolvePlatformSelection(apps, sessions, { appId: 'missing', sessionId: 'gone' }),
    { app: apps[0], sessionId: 's-new' }
  );
  assert.deepEqual(
    resolvePlatformSelection([apps[0]], sessions, { appId: '1', sessionId: 's-old' }),
    { app: apps[0], sessionId: 's-new' }
  );
});

test('maps job_mgmt_enabled only when the published skill turned the tool on', () => {
  const apps = mapPlatformApplications([
    { id: 8, skill_id: 88, name: '888', skill_name: '空白', job_mgmt_enabled: true },
    { id: 9, skill_id: 89, skill_name: 'plain', job_mgmt_enabled: false },
    { id: 10, skill_id: 90, skill_name: 'missing' },
  ]);
  assert.equal(apps[0].name, '888（空白）');
  assert.equal(apps[0].jobMgmtEnabled, true);
  assert.equal(apps[1].jobMgmtEnabled, undefined);
  assert.equal(apps[2].jobMgmtEnabled, undefined);
});

test('maps enable_conversation_history only hiding the ring when the skill saved false', () => {
  const apps = mapPlatformApplications([
    { id: 1, skill_id: 10, skill_name: 'on' },
    { id: 2, skill_id: 20, skill_name: 'off', enable_conversation_history: false },
    { id: 3, skill_id: 30, skill_name: 'explicit-on', enable_conversation_history: true },
  ]);
  assert.equal(apps[0].enableConversationHistory, true);
  assert.equal(apps[1].enableConversationHistory, false);
  assert.equal(apps[2].enableConversationHistory, true);
});

test('published-app refetch keeps the current app, or falls back when it was disabled', () => {
  const remaining = {
    id: '2',
    name: '配置检查',
    channelId: '2',
    skillId: '20',
    skillName: 'cfg-skill',
  };
  const current = {
    id: '1',
    name: 'K8s RCA',
    channelId: '1',
    skillId: '10',
    skillName: 'K8s RCA',
  };
  const renamed = { ...current, name: '值班助手（已改名）' };
  assert.deepEqual(
    mergePlatformCurrentApp([remaining, renamed], current, {
      appId: current.id,
      sessionId: 's-old',
    }),
    renamed
  );
  assert.deepEqual(
    mergePlatformCurrentApp([remaining], current, {
      appId: current.id,
      sessionId: 's-old',
    }),
    remaining
  );
  assert.equal(
    mergePlatformCurrentApp([], current, { appId: current.id, sessionId: 's-old' }),
    null
  );
});

test('host and webchat share the published-app refresh event name', () => {
  assert.equal(WEBCHAT_APPS_CHANGED_EVENT, 'bk-webchat:apps-changed');
});

test('draft sessions do not refetch history; clicking the current session does not either', () => {
  const sessions = [{ id: 's-real' }];
  assert.equal(
    shouldFetchPlatformMessages({
      sessionId: 'session_1',
      loadedSessionId: null,
      sessions,
    }),
    false
  );
  assert.equal(
    shouldFetchPlatformMessages({
      sessionId: 's-real',
      loadedSessionId: 's-real',
      sessions,
    }),
    false
  );
  assert.equal(
    shouldFetchPlatformMessages({
      sessionId: 's-real',
      loadedSessionId: 'session_1',
      sessions,
    }),
    true
  );
  assert.equal(
    shouldFetchPlatformMessages({
      sessionId: 'session_1',
      loadedSessionId: 'session_1',
      sessions: [{ id: 'session_1' }],
    }),
    false
  );
});

test('session list refreshes after a finished run, not the connect handshake', () => {
  assert.equal(shouldRefreshPlatformSessions('connecting', 'connected'), false);
  assert.equal(shouldRefreshPlatformSessions('idle', 'connected'), false);
  assert.equal(shouldRefreshPlatformSessions('chatting', 'connected'), true);
  assert.equal(shouldRefreshPlatformSessions('error', 'idle'), true);
});

test('draft session title comes from the first user message', () => {
  assert.equal(sessionTitleFromUserContent('分析下CPU时间分布'), '分析下CPU时间分布');
  assert.equal(
    sessionTitleFromUserContent([{ type: 'message', message: '介绍下系统负载趋势' }]),
    '介绍下系统负载趋势'
  );
  assert.equal(sessionTitleFromUserContent('   '), '新会话');
});

test('maps history messages to readable text, including object payloads', () => {
  const messages = mapPlatformMessages([
    {
      id: 1,
      conversation_role: 'user',
      conversation_content: 'hello',
      conversation_time: '2026-01-01T00:00:00Z',
    },
    {
      id: 2,
      conversation_role: 'bot',
      conversation_content: { content: 'report body', extra: true },
    },
  ]);

  assert.equal(messages[0].sender, 'user');
  assert.equal(messages[0].content, 'hello');
  assert.equal(messages[1].sender, 'bot');
  assert.equal(messages[1].content, 'report body');
});

test('history replay keeps the choice description in the interactive card', () => {
  const history = assembleAguiHistoryParts([
    { type: 'TEXT_MESSAGE_CONTENT', delta: '作业等待确认。' },
    {
      type: 'CUSTOM',
      name: 'user_choice_request',
      value: { choice_id: 'script-1', title: '请确认脚本', description: '可直接回复序号。', options: ['确认执行', '取消'] },
    },
  ]);
  assert.ok(history);
  assert.equal(history.text, '作业等待确认。');
  assert.deepEqual(history.contentChunks, [{ type: 'text', content: '作业等待确认。' }]);
  assert.equal(history.structured.userChoiceRequests?.[0].description, '可直接回复序号。');
});

test('history restores standalone script output and omits internal job records', () => {
  const jobRecord = { type: 'CUSTOM', name: 'job_record', value: { task_id: 46, description: '内部记录' } };
  const jobOutput = {
    type: 'CUSTOM',
    name: 'job_script_output',
    value: { task_id: 46, status: '成功', targets: [{ name: 'node', stdout: '第一行\n第二行', stderr: '故障文本' }] },
  };
  const messages = mapPlatformMessages([
    { id: 1, role: 'assistant', content: [jobRecord] },
    { id: 2, role: 'assistant', content: [jobRecord, jobOutput] },
  ]);
  assert.deepEqual(messages.map(message => [message.id, message.content]), [['2', '']]);
  const previousOutput = { ...jobOutput, value: { task_id: '46', status: '执行中' } };
  const history = assembleAguiHistoryParts([jobRecord, previousOutput, jobOutput]);
  assert.ok(history);
  assert.deepEqual(history.contentChunks, []);
  assert.deepEqual(history.structured.jobOutputs?.map(output => ({
    taskId: output.task_id,
    stdout: output.targets?.[0]?.stdout,
    stderr: output.targets?.[0]?.stderr,
  })), [{ taskId: 46, stdout: '第一行\n第二行', stderr: '故障文本' }]);
});

test('replaying an interrupted follow-up keeps its known steps and omits transient activity', () => {
  const step = (phase: string, index: number) => ({
    type: 'CUSTOM', name: 'planned_execution_step',
    value: { phase, step_index: index, total_steps: 2, objective: 'Step ' + index },
  });
  const activity = { type: 'CUSTOM', name: 'planned_execution_activity', value: { step_index: 2, activity: 'reviewing', task_id: 18 } };
  const history = assembleAguiHistoryParts([step('start', 1), step('end', 1), step('start', 2), activity]);
  assert.ok(history);
  assert.deepEqual(history.plannedSteps.map(step => step.status), ['done', 'running']);
  assert.equal(history.text, '');
  assert.deepEqual(history.structured, {});
  assert.deepEqual(history.contentChunks, []);
});

test('history replay keeps uploaded file metadata on the user message', () => {
  const messages = mapPlatformMessages([
    {
      id: 9,
      conversation_role: 'user',
      conversation_content: '文件内容是什么',
      conversation_time: '2026-01-01T00:00:00Z',
      attachments: [{ id: 11, name: '1111.txt', mime: 'text/plain', size: 20, status: 'ready' }],
    },
    {
      id: 10,
      conversation_role: 'user',
      conversation_content: '',
      attachments: [{ id: 12, name: 'only.pdf', mime: 'application/pdf', size: 4, status: 'ready' }],
    },
  ]);

  assert.equal(messages.length, 2);
  assert.deepEqual(messages[0].metadata?.attachments, [
    { id: 11, name: '1111.txt', mime: 'text/plain', size: 20, status: 'ready' },
  ]);
  assert.equal(messages[1].content, '');
  assert.deepEqual(messages[1].metadata?.attachments, [
    { id: 12, name: 'only.pdf', mime: 'application/pdf', size: 4, status: 'ready' },
  ]);
});

test('assembles stored AG-UI event dumps into readable assistant text', () => {
  const pythonish = mapPlatformMessages([
    {
      id: 3,
      conversation_role: 'bot',
      conversation_content:
        "{'messageId': 'msg_1', 'delta': '集群', 'type': 'TEXT_MESSAGE_CONTENT', 'timestamp': 1}{'messageId': 'msg_1', 'delta': '健康', 'type': 'TEXT_MESSAGE_CONTENT'}",
    },
  ]);
  assert.equal(pythonish[0].content, '集群健康');

  const jsonArray = mapPlatformMessages([
    {
      id: 4,
      conversation_role: 'bot',
      conversation_content: JSON.stringify([
        { type: 'TEXT_MESSAGE_START', messageId: 'm2', role: 'assistant' },
        { type: 'TEXT_MESSAGE_CONTENT', messageId: 'm2', delta: 'Hello' },
        { type: 'TEXT_MESSAGE_CONTENT', messageId: 'm2', delta: '!' },
      ]),
    },
  ]);
  assert.equal(jsonArray[0].content, 'Hello!');

  const eventObject = mapPlatformMessages([
    {
      id: 5,
      conversation_role: 'bot',
      conversation_content: { type: 'TEXT_MESSAGE_CONTENT', delta: 'PVC' },
    },
  ]);
  assert.equal(eventObject[0].content, 'PVC');
});

test('drops protocol-only AG-UI dumps and keeps assistant text from mixed dumps', () => {
  const protocolOnly = mapPlatformMessages([
    {
      id: 10,
      conversation_role: 'bot',
      conversation_content:
        "[{'type': 'RUN_STARTED', 'threadId': 't1'}, {'type': 'CUSTOM', 'name': 'agent_step_progress', 'value': {'index': 1}}]",
    },
  ]);
  assert.equal(protocolOnly.length, 0);

  const mixed = mapPlatformMessages([
    {
      id: 11,
      conversation_role: 'bot',
      conversation_content:
        "[{'type': 'RUN_STARTED'}, {'type': 'TEXT_MESSAGE_CONTENT', 'delta': '工作负载正常'}, {'type': 'CUSTOM', 'name': 'agent_step_progress', 'value': {'status': 'running'}}]",
    },
  ]);
  assert.equal(mixed[0].content, '工作负载正常');
});

test('history replay keeps THINKING text on metadata, not in the answer bubble', () => {
  const replayed = mapPlatformMessages([
    {
      id: 13,
      conversation_role: 'bot',
      conversation_content: JSON.stringify([
        { type: 'RUN_STARTED' },
        { type: 'THINKING', delta: 'Guang' },
        { type: 'THINKING', delta: 'zhou is the capital' },
        { type: 'TEXT_MESSAGE_CONTENT', delta: '广州是广东省省会' },
        { type: 'RUN_FINISHED' },
      ]),
    },
  ]);
  assert.equal(replayed[0].content, '广州是广东省省会');
  assert.equal(replayed[0].metadata?.thinking, 'Guangzhou is the capital');
  assert.equal(replayed[0].metadata?.isThinking, false);
});

test('planned execution CUSTOM events stay out of chat bubbles', () => {
  // 实时流（Chat.applyCustomEvent）与历史回放共用同一份静默清单
  assert.equal(isSilentCustomEvent('stream_keepalive'), true);
  assert.equal(isSilentCustomEvent('planned_step_hidden_text'), true);
  assert.equal(isSilentCustomEvent('planned_execution_status'), true);
  assert.equal(isSilentCustomEvent('planned_execution_step'), true);
  assert.equal(isSilentCustomEvent('wiki_citations'), true);
  assert.equal(isSilentCustomEvent('wiki_material_write'), true);
  assert.equal(isSilentCustomEvent('llm_context_usage'), true);
  assert.equal(isSilentCustomEvent('approval_request'), true);
  assert.equal(isSilentCustomEvent('config_analysis_report'), true);

  const planned = mapPlatformMessages([
    {
      id: 12,
      conversation_role: 'bot',
      conversation_content: JSON.stringify([
        { type: 'RUN_STARTED' },
        { type: 'CUSTOM', name: 'planned_execution_status', value: { phase: 'planning' } },
        {
          type: 'CUSTOM',
          name: 'planned_execution_step',
          value: { phase: 'start', step_index: 1, total_steps: 1, objective: '查询当前时间', tools: ['get_current_time'] },
        },
        { type: 'TEXT_MESSAGE_CONTENT', delta: '现在是下午两点' },
        { type: 'RUN_FINISHED' },
      ]),
    },
  ]);
  assert.equal(planned[0].content, '现在是下午两点');
});

test('wiki material write stays inside the tool call, not the chat bubble', () => {
  const replayed = mapPlatformMessages([
    {
      id: 22,
      conversation_role: 'bot',
      conversation_content: JSON.stringify([
        { type: 'RUN_STARTED' },
        { type: 'TOOL_CALL_START', toolCallId: 'tc-w', toolCallName: 'save_wiki_material' },
        { type: 'TOOL_CALL_END', toolCallId: 'tc-w' },
        {
          type: 'TOOL_CALL_RESULT',
          toolCallId: 'tc-w',
          content: '正在写入，请在此等待结果',
        },
        {
          type: 'CUSTOM',
          name: 'wiki_material_write',
          value: { material_id: 22, phase: 'writing', summary: '正在写入，请在此等待结果' },
        },
        { type: 'RUN_FINISHED' },
      ]),
    },
  ]);
  assert.equal(replayed[0].content, '');
  assert.equal(String(replayed[0].content).includes('wiki_material_write'), false);
  const chunks = replayed[0].metadata?.contentChunks as Array<{ type: string; toolCalls?: Array<{ result?: string }> }>;
  assert.equal(chunks[0].toolCalls?.[0].result, '正在写入，请在此等待结果');
  assert.deepEqual(replayed[0].metadata?.wikiMaterialWrites, [
    {
      material_id: 22,
      phase: 'writing',
      summary: '正在写入，请在此等待结果',
      received_at: 0,
    },
  ]);
});

test('history replay restores tool call args for webchat display', () => {
  const replayed = mapPlatformMessages([
    {
      id: 21,
      conversation_role: 'bot',
      conversation_content: JSON.stringify([
        { type: 'RUN_STARTED' },
        { type: 'TOOL_CALL_START', toolCallId: 'tc-1', toolCallName: 'cmdb_search_instances' },
        {
          type: 'TOOL_CALL_ARGS',
          toolCallId: 'tc-1',
          delta: '{"model_id":"host","query_list":[{"field":"inst_name","value":"fusion-collector-default"}]}',
        },
        { type: 'TOOL_CALL_END', toolCallId: 'tc-1' },
        {
          type: 'TOOL_CALL_RESULT',
          toolCallId: 'tc-1',
          content: '{"success":true,"data":{"count":0,"items":[]}}',
        },
        { type: 'TEXT_MESSAGE_CONTENT', delta: '未查到这台主机' },
        { type: 'RUN_FINISHED' },
      ]),
    },
  ]);
  assert.equal(replayed[0].content, '未查到这台主机');
  assert.deepEqual(replayed[0].metadata?.contentChunks, [
    {
      type: 'toolCalls',
      toolCalls: [
        {
          id: 'tc-1',
          name: 'cmdb_search_instances',
          args: '{"model_id":"host","query_list":[{"field":"inst_name","value":"fusion-collector-default"}]}',
          result: '{"success":true,"data":{"count":0,"items":[]}}',
          status: 'completed',
        },
      ],
    },
    { type: 'text', content: '未查到这台主机' },
  ]);
});

test('removes a history session and clears current when it was selected', () => {
  const sessions = [
    { id: 's-new', title: '最新' },
    { id: 's-old', title: '更早' },
  ];
  assert.equal(isPersistedPlatformSession('s-old', sessions), true);
  assert.equal(isPersistedPlatformSession('session_draft', sessions), false);
  assert.deepEqual(removePlatformSession(sessions, 's-old', 's-new'), {
    sessions: [{ id: 's-new', title: '最新' }],
    currentId: 's-new',
  });
  assert.deepEqual(removePlatformSession(sessions, 's-new', 's-new'), {
    sessions: [{ id: 's-old', title: '更早' }],
    currentId: null,
  });
});

test('formats session timestamps in Chinese relative units', () => {
  const now = Date.parse('2026-08-18T10:00:00Z');
  assert.equal(formatSessionTime('2026-08-18T09:59:40Z', now), '刚刚');
  assert.equal(formatSessionTime('2026-08-18T09:36:00Z', now), '24 分钟前');
  assert.equal(formatSessionTime('2026-08-18T07:00:00Z', now), '3 小时前');
  assert.equal(formatSessionTime('2026-08-17T09:00:00Z', now), '昨天');
  assert.equal(formatSessionTime(undefined, now), undefined);
});

test('dock collapsed helpers default to collapsed when storage is empty', () => {
  // PlatformChat uses in-memory collapsed state; helpers stay available for other hosts.
  const store = new Map<string, string>();
  const storage = {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => {
      store.set(key, value);
    },
  };
  const key = dockCollapsedStorageKey('webchat:platform', 'alice', '7');
  assert.equal(key, 'webchat:platform:collapsed:alice:7');
  assert.equal(readDockCollapsed(storage, key), true);
  writeDockCollapsed(storage, key, true);
  assert.equal(readDockCollapsed(storage, key), true);
  writeDockCollapsed(storage, key, false);
  assert.equal(readDockCollapsed(storage, key), false);
  assert.equal(readDockCollapsed({ getItem: () => null }, key), true);
});

test('hides the launcher when the published app list is empty and the host is not a manager', () => {
  assert.equal(shouldShowPlatformLauncher({ appCount: 2, canManageAgents: false }), true);
  assert.equal(shouldShowPlatformLauncher({ appCount: 0, canManageAgents: false }), false);
  assert.equal(shouldShowPlatformLauncher({ appCount: 0, canManageAgents: true }), true);
  assert.equal(shouldShowPlatformLauncher({ appCount: 0 }), true);
});

test('dock inset matches the open pane and drops to zero when collapsed or fullscreen', () => {
  assert.equal(
    platformDockInsetWidth({ visible: true }),
    PLATFORM_DOCK_CHAT_WIDTH,
  );
  assert.equal(
    platformDockInsetWidth({ visible: true, historyOpen: true }),
    PLATFORM_DOCK_CHAT_WIDTH + PLATFORM_HISTORY_RAIL_DOCK,
  );
  assert.equal(platformDockInsetWidth({ visible: false }), 0);
  assert.equal(platformDockInsetWidth({ visible: true, fullscreen: true }), 0);
  assert.equal(
    platformDockInsetWidth({ visible: true, fullscreen: true, historyOpen: true }),
    0,
  );
  assert.equal(platformDockInsetWidth({ visible: true, chatWidth: 520 }), 520);
  assert.equal(
    platformDockInsetWidth({ visible: true, historyOpen: true, chatWidth: 520 }),
    520 + PLATFORM_HISTORY_RAIL_DOCK,
  );
  const insetViewport = 1000;
  const insetHalf = Math.round(insetViewport * PLATFORM_DOCK_MAX_VIEWPORT_RATIO);
  assert.equal(
    platformDockInsetWidth({
      visible: true,
      historyOpen: true,
      viewportWidth: insetViewport,
    }),
    insetHalf,
  );
  assert.equal(
    platformDockInsetWidth({
      visible: true,
      historyOpen: true,
      chatWidth: 520,
      viewportWidth: insetViewport,
    }),
    insetHalf,
  );
});

test('dock chat width clamps and grows when the pointer moves left', () => {
  const viewport = 1000;
  const half = Math.round(viewport * PLATFORM_DOCK_MAX_VIEWPORT_RATIO);
  assert.equal(clampPlatformDockChatWidth(200), 320);
  assert.equal(clampPlatformDockChatWidth(1200), 1200);
  assert.equal(clampPlatformDockChatWidth(1200, viewport), half);
  const historyChat = clampPlatformDockChatWidth(1200, viewport, true);
  assert.equal(historyChat, half - PLATFORM_HISTORY_RAIL_DOCK);
  assert.equal(historyChat + PLATFORM_HISTORY_RAIL_DOCK, half);
  assert.ok(historyChat < PLATFORM_DOCK_CHAT_MIN_WIDTH);
  const narrow = 400;
  const narrowHalf = Math.round(narrow * PLATFORM_DOCK_MAX_VIEWPORT_RATIO);
  const narrowRail = platformHistoryRailDockWidth(narrow);
  const narrowChat = clampPlatformDockChatWidth(1200, narrow, true);
  assert.equal(narrowRail, narrowHalf);
  assert.equal(narrowChat + narrowRail, narrowHalf);
  assert.equal(
    platformDockInsetWidth({
      visible: true,
      historyOpen: true,
      chatWidth: 1200,
      viewportWidth: narrow,
    }),
    narrowHalf,
  );
  assert.equal(clampPlatformDockChatWidth(Number.NaN), PLATFORM_DOCK_CHAT_WIDTH);
  assert.equal(nextPlatformDockChatWidth(380, -40), 420);
  assert.equal(nextPlatformDockChatWidth(380, 100), 320);
  assert.equal(readPlatformWebchatWidth({ result: true, data: [], webchat_width: 480 }), 480);
  assert.equal(readPlatformWebchatWidth({ result: true, data: [] }), PLATFORM_DOCK_CHAT_WIDTH);
  assert.equal(
    resolvePlatformWebchatWidthUrl({
      applicationsUrl: '/api/proxy/opspilot/skill_channel/platform/',
    }),
    '/api/proxy/opspilot/skill_channel/platform/width/',
  );
  assert.equal(
    resolvePlatformWebchatWidthUrl({
      applicationsUrl: '/api/proxy/opspilot/skill_channel/platform/',
      webchatWidthUrl: '/custom/width/',
    }),
    '/custom/width/',
  );
});

test('fab drag ignores jitter and clamps to the viewport', () => {
  assert.equal(shouldTreatAsFabDrag(3, 3), false);
  assert.equal(shouldTreatAsFabDrag(6, 0), true);
  const viewport = { width: 400, height: 300 };
  assert.deepEqual(
    clampFabPosition({ right: -40, bottom: 900 }, viewport),
    { right: 8, bottom: 300 - FAB_SIZE - 8 },
  );
  assert.deepEqual(
    moveFabPosition({ right: 12, bottom: 16 }, { dx: 20, dy: -30 }, viewport),
    { right: 8, bottom: 46 },
  );
});

test('fab position persists per user and team', () => {
  const store = new Map<string, string>();
  const storage = {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => {
      store.set(key, value);
    },
  };
  const key = fabPositionStorageKey('webchat:platform', 'alice', '7');
  assert.equal(key, 'webchat:platform:fab:alice:7');
  assert.equal(readFabPosition(storage, key), null);
  writeFabPosition(storage, key, { right: 40, bottom: 80 });
  assert.deepEqual(readFabPosition(storage, key), { right: 40, bottom: 80 });
  assert.deepEqual(DEFAULT_FAB_POSITION, { right: 12, bottom: 16 });
});

test('history preserves Python keywords and braces in quotes across adjacent events', () => {
  const raw = "{'type':'TEXT_MESSAGE_CONTENT','delta':'True {None} \r\n \"x\"','ok':False}" +
    '{"type":"TEXT_MESSAGE_CONTENT","delta":"}\\\"{"}';
  assert.equal(assembleAguiHistoryParts(raw)?.text, 'True {None} \r\n "x"}"{');
  assert.equal(assembleAguiHistoryParts("[{'type':'TEXT_MESSAGE_CONTENT','delta':'x',}]"), null);
});

test('preserves steering in stored history without including progress in the final answer', () => {
  const events = [
    { type: 'RUN_STARTED', rawEvent: { inline_activity: true } },
    { type: 'TEXT_MESSAGE_CONTENT', delta: 'draft' },
    { type: 'CUSTOM', name: 'conversation_steer', value: { id: 'a', message: 'only active' } },
    { type: 'TEXT_MESSAGE_CONTENT', delta: 'final' },
    { type: 'RUN_FINISHED' },
  ];
  const [answer] = mapPlatformMessages([{ conversation_role: 'assistant', content: JSON.stringify(events) }]);
  assert.equal(answer.content, 'final');
  assert.deepEqual(answer.metadata?.contentChunks, [
    { type: 'text', content: 'draft', activity: true },
    { type: 'steer', id: 'a', content: 'only active' },
    { type: 'text', content: 'final' },
  ]);
});
