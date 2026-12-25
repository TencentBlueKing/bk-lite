import assert from 'node:assert/strict';
import { webcrypto } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import React from 'react';
import { act, create } from 'react-test-renderer';
import { build } from 'esbuild';

globalThis.crypto ??= webcrypto;
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const output = fs.mkdtempSync(path.join(root, '.test-session-isolation-'));
process.on('exit', () => fs.rmSync(output, { recursive: true, force: true }));
const icons = [
  'ArrowRightOutlined', 'UpOutlined', 'PauseCircleOutlined', 'PlayCircleOutlined', 'SendOutlined', 'FileTextOutlined', 'CodeOutlined',
  'ArrowUpOutlined', 'BranchesOutlined', 'CheckOutlined', 'ClockCircleOutlined', 'CloseOutlined', 'CopyOutlined',
  'DislikeFilled', 'DislikeOutlined', 'DownOutlined', 'EditOutlined', 'FormOutlined', 'InfoCircleOutlined',
  'RightOutlined', 'SearchOutlined', 'ToolOutlined', 'LikeFilled', 'LikeOutlined', 'ReloadOutlined',
];
const stubs = new Map([
  ['./components/PillComposer', `const React = require('react'); exports.PillComposer = (props) => React.createElement('button', {'data-send': true, disabled: props.loading, onClick: () => props.onSubmit('run')}, 'send');`],
  ['@ant-design/icons', icons.map(name => `exports.${name} = () => null;`).join('\n')],
  ['@ant-design/x', `exports.Bubble = () => null; exports.Sender = () => null;`],
]);
await build({
  entryPoints: [path.join(root, 'packages/webchat-ui/src/PlatformChat.tsx')],
  bundle: true,
  platform: 'node',
  format: 'cjs',
  external: ['react', 'react-dom'],
  alias: { '@webchat/core': path.join(root, 'packages/webchat-core/src/index.ts') },
  loader: { '.css': 'empty' },
  outfile: path.join(output, 'component.cjs'),
  plugins: [{
    name: 'visual-only-stubs',
    setup(build) {
      build.onResolve({filter: /.*/}, args => stubs.has(args.path) ? {path: args.path, namespace: 'stub'} : null);
      build.onLoad({filter: /.*/, namespace: 'stub'}, args => ({contents: stubs.get(args.path), loader: 'js'}));
    },
  }],
});
const { PlatformChat } = createRequire(import.meta.url)(path.join(output, 'component.cjs'));

function visible(node) {
  for (let current = node; current; current = current.parent) {
    if (current.props?.hidden || (current.props?.className || '').split(/\s+/).includes('hidden') || current.props?.style?.display === 'none') return false;
  }
  return true;
}

function visibleText(renderer) {
  const text = node => typeof node === 'string' ? node : node.children.map(text).join('');
  return renderer.root.findAll(node => node.props['data-chat-message-id'] && visible(node))
    .map(text).join('\n');
}

const settle = () => new Promise(resolve => setTimeout(resolve, 0));

async function openDock({ runs, history = [], collectContext, feedback } = {}) {
  const previous = { window: globalThis.window, document: globalThis.document, fetch: globalThis.fetch };
  globalThis.window = {
    innerWidth: 1280, innerHeight: 800,
    localStorage: {getItem: () => null, setItem() {}, removeItem() {}},
    addEventListener() {}, removeEventListener() {},
  };
  globalThis.document = {
    body: {style: {}}, documentElement: {style: {setProperty() {}}},
    visibilityState: 'visible', addEventListener() {}, removeEventListener() {}, querySelector: () => null,
  };
  const streams = new Map();
  const historyReads = [];
  const json = data => new Response(JSON.stringify({result: true, data}), {headers: {'content-type': 'application/json'}});
  globalThis.fetch = async (url, init = {}) => {
    const target = String(url);
    if (target.includes('/fixture/apps')) return json([{id: 'app-1', channel_id: runs ? '123' : 'channel-1', name: '助手'}]);
    if (target.includes('/fixture/sessions')) return json([
      {session_id: 'session-a', title: '对话 A'}, {session_id: 'session-b', title: '对话 B'},
    ]);
    if (target.includes('/fixture/messages')) {
      historyReads.push(target);
      return json(typeof history === 'function' ? history(target.split('session_id=')[1]) : history);
    }
    if (target === '/fixture/runs') return json(await runs(JSON.parse(init.body)));
    if (target.startsWith('/fixture/feedback/')) return json(feedback(target, JSON.parse(init.body)));
    if (target.includes('/fixture/delete')) return json({});
    if (target.includes('/fixture/chat')) {
      const {session_id} = JSON.parse(init.body);
      let controller;
      const body = new ReadableStream({start(value) {controller = value;}});
      streams.set(session_id, {controller, signal: init.signal});
      return new Response(body, {headers: {'content-type': 'text/event-stream'}});
    }
    throw new Error(`Unexpected fetch: ${target}`);
  };
  const platform = {
    applicationsUrl: '/fixture/apps', sessionsUrl: '/fixture/sessions?channel_id={channelId}',
    messagesUrl: '/fixture/messages?session_id={sessionId}', chatUrlTemplate: '/fixture/chat/{channelId}',
    deleteSessionUrl: '/fixture/delete/{sessionId}',
    conversationRunsUrl: runs ? '/fixture/runs' : undefined,
    feedbackUrl: feedback ? '/fixture/feedback/{channelId}/{messageId}' : undefined,
  };
  let renderer;
  await act(async () => { renderer = create(React.createElement(PlatformChat, {platform, collectContext, streamingTextBatching: false})); });
  await act(async () => {
    renderer.root.findByProps({'aria-label': '打开对话'}).props.onClick({preventDefault() {}});
    await settle();
  });
  return {
    renderer, streams, historyReads,
    async select(title) {
      if (!renderer.root.findAllByType('aside').length) {
        await act(async () => renderer.root.findByProps({'aria-label': '历史会话'}).props.onClick());
      }
      const item = renderer.root.findAll(node => node.type === 'button' && node.props['aria-label'] === title)[0];
      assert.ok(item, `Missing session: ${title}`);
      await act(async () => {item.props.onClick(); await settle();});
    },
    async send() {
      await act(async () => {
        renderer.root.findAll(node => node.type === 'button' && node.props['data-send'] && visible(node))[0].props.onClick();
        await settle();
      });
    },
    async emit(sessionId, ...events) {
      await act(async () => {
        const stream = streams.get(sessionId);
        for (const event of events) stream.controller.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(event)}\n\n`));
        await settle();
      });
    },
    async finish(sessionId) {
      await act(async () => { streams.get(sessionId).controller.close(); await settle(); });
    },
    async close() {
      await act(async () => renderer.unmount());
      Object.assign(globalThis, previous);
    },
  };
}

test('切换对话后旧 SSE 结果留在原对话，两条流互不覆盖', async () => {
  const dock = await openDock();
  try {
    await dock.select('对话 A');
    await dock.send();
    await dock.emit('session-a', {type: 'TEXT_MESSAGE_START', messageId: 'a', role: 'assistant'}, {type: 'TEXT_MESSAGE_CONTENT', messageId: 'a', delta: 'A 开始'});
    assert.match(visibleText(dock.renderer), /A 开始/);
    await dock.select('对话 B');
    await dock.emit('session-a', {type: 'TEXT_MESSAGE_CONTENT', messageId: 'a', delta: '，A 完成'});
    assert.doesNotMatch(visibleText(dock.renderer), /A 完成/);
    assert.equal(dock.streams.get('session-a').signal.aborted, false, '切换对话不得中止原执行');
    await dock.send();
    await dock.emit('session-b', {type: 'TEXT_MESSAGE_START', messageId: 'b', role: 'assistant'}, {type: 'TEXT_MESSAGE_CONTENT', messageId: 'b', delta: 'B 结果'});
    await dock.emit('session-a', {type: 'TEXT_MESSAGE_END', messageId: 'a'}, {type: 'RUN_FINISHED', threadId: 'a', runId: 'a'});
    await dock.finish('session-a');
    const activeSend = dock.renderer.root.findAll(node => node.type === 'button' && node.props['data-send'] && visible(node))[0];
    assert.equal(activeSend.props.disabled, true, 'A 请求结束不能解除 B 的执行中状态');
    assert.match(visibleText(dock.renderer), /B 结果/);
    assert.doesNotMatch(visibleText(dock.renderer), /A 完成/);
    await dock.select('对话 A');
    assert.match(visibleText(dock.renderer), /A 开始，A 完成/);
    assert.doesNotMatch(visibleText(dock.renderer), /B 结果/);
    assert.equal(dock.historyReads.filter(url => url.includes('session-a')).length, 1, '返回运行中的对话不得用历史快照覆盖流式状态');
  } finally { await dock.close(); }
});

test('后台对话生成的文件不进入当前对话文件列表', async () => {
  const dock = await openDock();
  try {
    await dock.select('对话 A');
    await dock.send();
    await dock.select('对话 B');
    await dock.emit('session-a',
      {type: 'TOOL_CALL_START', toolCallId: 'export-a', toolCallName: 'generate_attachment_file'},
      {type: 'TOOL_CALL_RESULT', messageId: 'result-a', toolCallId: 'export-a', content: JSON.stringify({filename: 'A-report.xlsx', file_url: '/api/proxy/opspilot/download/a/'})},
    );
    await act(async () => dock.renderer.root.findByProps({'aria-label': '已生成文件'}).props.onClick());
    assert.equal(dock.renderer.root.findAllByProps({title: 'A-report.xlsx'}).length, 0);
    await dock.select('对话 A');
    await act(async () => dock.renderer.root.findByProps({'aria-label': '已生成文件'}).props.onClick());
    assert.equal(dock.renderer.root.findAllByProps({title: 'A-report.xlsx'}).length, 1);
  } finally { await dock.close(); }
});

test('新对话执行期间切走后仍可从历史栏返回，结果不丢失', async () => {
  const dock = await openDock();
  try {
    await act(async () => {
      dock.renderer.root.findByProps({'aria-label': '新对话'}).props.onClick();
      await settle();
    });
    await dock.send();
    const draftId = [...dock.streams.keys()][0];
    await dock.select('对话 B');
    await dock.emit(draftId, {type: 'TEXT_MESSAGE_START', messageId: 'draft', role: 'assistant'}, {type: 'TEXT_MESSAGE_CONTENT', messageId: 'draft', delta: 'draft result'});
    assert.doesNotMatch(visibleText(dock.renderer), /draft result/);
    await dock.select('run');
    assert.match(visibleText(dock.renderer), /draft result/);
    assert.equal(dock.streams.get(draftId).signal.aborted, false);
  } finally { await dock.close(); }
});

test('删除后台对话只回收该对话的流，当前对话继续执行', async () => {
  const dock = await openDock();
  try {
    await dock.select('对话 A');
    await dock.send();
    await dock.select('对话 B');
    await dock.send();
    const row = dock.renderer.root.findByProps({'aria-label': '对话 A'}).parent;
    await act(async () => row.findByProps({'aria-label': '删除会话'}).props.onClick());
    await act(async () => {
      row.findAll(node => node.type === 'button' && node.children.includes('删除'))[0].props.onClick();
      await settle();
    });
    assert.equal(dock.streams.get('session-a').signal.aborted, true);
    assert.equal(dock.streams.get('session-b').signal.aborted, false);
    await dock.emit('session-b', {type: 'TEXT_MESSAGE_START', messageId: 'b', role: 'assistant'}, {type: 'TEXT_MESSAGE_CONTENT', messageId: 'b', delta: 'B still running'});
    assert.match(visibleText(dock.renderer), /B still running/);
  } finally { await dock.close(); }
});

test('平台对话恢复时按回执去重，生成中提交的下一条消息保留页面上下文', async () => {
  const commands = [];
  const turn = { id: 'r', client_id: 'i', created_at: Date.now(), message: '新问题', status: 'running', user_message_id: 3 };
  const dock = await openDock({
    history: [
      { id: 1, conversation_role: 'user', content: '历史问题' },
      { id: 2, conversation_role: 'assistant', content: '历史回答' },
      { id: 3, conversation_role: 'user', content: '新问题' },
    ],
    runs(command) {
      commands.push(command);
      const runs = [{ ...turn, id: 'old', status: 'completed', user_message_id: 1, assistant_message_id: 2 }, turn];
      if (command.action === 'submit') runs.push({ ...turn, id: 'q', message: command.payload.message, status: 'queued' });
      return { runs, session_id: command.session_id, instructions: [], paused: false, has_more: false,
        events: [
          { run_id: 'old', seq: 1, event: { type: 'TEXT_MESSAGE_CONTENT', messageId: 'old', delta: '重复历史回答' } },
          { run_id: 'r', seq: 2, event: { type: 'RUN_STARTED' } },
          { run_id: 'r', seq: 3, event: { type: 'TEXT_MESSAGE_START', messageId: 'reply', role: 'assistant' } },
          { run_id: 'r', seq: 4, event: { type: 'TEXT_MESSAGE_CONTENT', messageId: 'reply', delta: '分析中' } },
        ],
      };
    },
    collectContext: async () => ({ path: '/jobs' }),
  });
  try {
    await dock.select('对话 A');
    assert.equal(visibleText(dock.renderer), '历史问题\n历史回答\n新问题\n分析中');
    const current = type => dock.renderer.root.findAll(node => node.type === type && visible(node));
    await act(async () => { current('textarea')[0].props.onChange({ target: { value: '下一步' } }); });
    assert.equal(current('select').length, 0);
    const send = current('button').find(node => node.props['aria-label'] === '发送');
    assert.ok(send && !send.props.disabled);
    await act(async () => { send.props.onClick(); await settle(); });
    const steer = commands.find(item => item.action === 'steer');
    assert.equal(steer.run_id, 'r');
    assert.equal(steer.message, '下一步');
    assert.equal(commands.some(item => item.action === 'submit'), false);
    await act(async () => { current('textarea')[0].props.onChange({ target: { value: '下一步' } }); });
    await act(async () => { current('textarea')[0].props.onKeyDown({ key: 'Enter', metaKey: true, preventDefault() {} }); await settle(); });
    const request = commands.find(item => item.action === 'submit');
    assert.equal(request.session_id, 'session-a');
    assert.equal(request.target_id, 123);
    assert.equal(request.entry, 'platform');
    assert.equal(request.after, 4);
    assert.equal(request.payload.message, '下一步');
    assert.deepEqual(request.payload.page_context, { path: '/jobs' });
    assert.equal(current('textarea')[0].props.value, '');
    assert.equal(visibleText(dock.renderer), '历史问题\n历史回答\n新问题\n分析中');
    assert.equal(dock.streams.size, 0);
  } finally { await dock.close(); }
});

const actionButtons = (renderer, id) => {
  const bubble = renderer.root.findAll(node => node.props['data-chat-message-id'] === id && visible(node))[0];
  assert.ok(bubble, 'message ' + id);
  return bubble.findAllByType('button');
};
const labels = buttons => buttons.map(button => button.props['aria-label']);
const click = async button => {
  assert.ok(button && !button.props.disabled);
  await act(async () => { await button.props.onClick(); await settle(); });
};
const inputs = renderer => renderer.root.findAll(node => node.type === 'textarea' && visible(node));
const change = (field, value) => act(async () => field.props.onChange({target: {value}}));
const question = { id: 1, conversation_role: 'user', content: '原问题' };
const answer = { id: 2, conversation_role: 'assistant', content: '原回答', feedback: null };
const historyRows = [question, answer, { ...question, id: 3, content: '最后的问题' }, { ...answer, id: 4, content: '最后的回答' }];
const stateFor = (command, data = {}) => ({
  session_id: command.fork_session_id || command.session_id, runs: [], events: [], instructions: [], paused: false, has_more: false,
  ...data,
});

test('平台问题创建分支时带入草稿和新附件，回答分支保留回答，原草稿不变', async () => {
  const commands = [];
  const file = {id: 56, name: 'report.txt', size: 50, mime: 'text/plain', status: 'ready'};
  const dock = await openDock({
    history: id => id === 'session-a' ? historyRows : commands.at(-1)?.role === 'assistant' ? [question, answer] : [],
    runs(command) {
      if (command.action === 'fork') {
        commands.push(command);
        return stateFor(command, {fork_attachments: [file]});
      }
      return stateFor(command);
    },
  });
  const { renderer } = dock;
  try {
    await dock.select('对话 A');
    await change(inputs(renderer)[0], '未发送草稿');
    assert.deepEqual(labels(actionButtons(renderer, '1')), ['复制', '从此处创建分支']);
    assert.deepEqual(labels(actionButtons(renderer, '3')), ['复制', '编辑']);
    assert.deepEqual(labels(actionButtons(renderer, '4')), ['复制', '从此处创建分支']);
    await click(actionButtons(renderer, '1')[1]);
    assert.equal(commands[0].role, 'user');
    assert.equal(commands[0].message_id, '1');
    assert.equal(commands[0].payload, undefined);
    assert.ok(dock.historyReads.includes('/fixture/messages?session_id=' + commands[0].fork_session_id));
    assert.equal(visibleText(renderer), '');
    assert.equal(inputs(renderer)[0].props.value, '原问题');
    assert.ok(renderer.root.findAll(node => visible(node) && node.children?.includes('report.txt')).length);
    await dock.select('对话 A');
    assert.equal(inputs(renderer)[0].props.value, '未发送草稿');
    await click(actionButtons(renderer, '2')[1]);
    assert.equal(commands[1].role, 'assistant');
    assert.equal(commands[1].message_id, '2');
    assert.equal(visibleText(renderer), '原问题\n原回答');
    assert.equal(inputs(renderer)[0].props.value, '');
  } finally { await dock.close(); }
});

test('最后问题行内编辑只提交一次新分支，保留提交时页面上下文和原对话', async () => {
  const commands = [];
  const dock = await openDock({
    history: id => id === 'session-a' ? historyRows : [question, answer],
    runs(command) { commands.push(command); return stateFor(command); },
    collectContext: async ({message}) => ({path: '/jobs', message}),
  });
  const {renderer} = dock;
  try {
    await dock.select('对话 A');
    await change(inputs(renderer)[0], '不应被发送');
    await click(actionButtons(renderer, '3')[1]);
    assert.equal(inputs(renderer)[0].props.value, '最后的问题');
    await change(inputs(renderer)[0], '修改后');
    await click(actionButtons(renderer, '3').find(button => button.children.includes('保存并发送')));
    const writes = commands.filter(c => c.action !== 'state');
    assert.equal(writes.length, 1);
    assert.equal(writes[0].action, 'fork');
    assert.equal(writes[0].role, 'user');
    assert.equal(writes[0].message_id, '3');
    assert.deepEqual(writes[0].payload, {message: '修改后', page_context: {path: '/jobs', message: '修改后'}});
    assert.equal(visibleText(renderer), '原问题\n原回答');
    assert.equal(inputs(renderer)[0].props.value, '');
    await dock.select('对话 A');
    assert.equal(visibleText(renderer), '原问题\n原回答\n最后的问题\n最后的回答');
    assert.equal(inputs(renderer).length, 1);
    assert.equal(inputs(renderer)[0].props.value, '不应被发送');
  } finally { await dock.close(); }
});

test('只有最后一轮可安全重试的失败回答有重试入口，停止回答只可复制', async () => {
  const commands = [];
  const dock = await openDock({
    history: id => id === 'session-a' ? historyRows : [],
    runs(command) {
      commands.push(command);
      return stateFor(command, {runs: command.action === 'fork' || command.session_id !== 'session-a' ? [] : [
        {id: 'r1', client_id: 'i1', message: '之前的问题', created_at: 1, status: 'stopped', user_message_id: 1, assistant_message_id: 2},
        {id: 'r2', client_id: 'i2', message: '最后的问题', created_at: 2, status: 'failed', user_message_id: 3, assistant_message_id: 4, can_replay: true},
      ]});
    },
  });
  try {
    await dock.select('对话 A');
    assert.deepEqual(labels(actionButtons(dock.renderer, '2')), ['复制']);
    assert.deepEqual(labels(actionButtons(dock.renderer, '4')), ['复制', '重试']);
    await click(actionButtons(dock.renderer, '4')[1]);
    const fork = commands.find(command => command.action === 'fork');
    assert.equal(fork.message_id, '3');
    assert.equal(fork.payload.message, '最后的问题');
  } finally { await dock.close(); }
});

test('平台沿用原反馈接口，评价可撤销，受限问题不会显示编辑或创建分支', async () => {
  const ratings = [];
  const dock = await openDock({
    history: historyRows.map(row => ({...row, can_replay: false})),
    runs: command => stateFor(command),
    feedback(url, body) {
      ratings.push({url, body});
      return {feedback: body.feedback};
    },
  });
  const {renderer} = dock;
  try {
    await dock.select('对话 A');
    assert.deepEqual(labels(actionButtons(renderer, '1')), ['复制']);
    assert.deepEqual(labels(actionButtons(renderer, '3')), ['复制']);
    const buttons = () => actionButtons(renderer, '4');
    assert.deepEqual(labels(buttons()), ['复制', '赞', '踩', '从此处创建分支']);
    await click(buttons()[1]);
    assert.equal(buttons()[1].props['aria-pressed'], true);
    assert.ok(labels(buttons()).includes('编辑反馈'));
    await click(buttons()[1]);
    assert.equal(buttons()[1].props['aria-pressed'], false);
    assert.deepEqual(ratings, ['like', null].map(feedback => ({
      url: '/fixture/feedback/123/4', body: {session_id: 'session-a', feedback},
    })));
  } finally { await dock.close(); }
});

test('切到其他对话时晚到的分支创建结果不会抢焦点', async () => {
  let finishFork;
  const dock = await openDock({
    history: id => id === 'session-a' ? [question, answer] : [{ ...question, content: '另一条会话' }],
    runs(command) {
      if (command.action !== 'fork') return stateFor(command);
      return new Promise(resolve => { finishFork = () => resolve(stateFor(command)); });
    },
  });
  try {
    await dock.select('对话 A');
    await click(actionButtons(dock.renderer, '2')[1]);
    await dock.select('对话 B');
    await act(async () => { finishFork(); await settle(); });
    assert.equal(visibleText(dock.renderer), '另一条会话');
  } finally { await dock.close(); }
});

test('分支历史读取失败时重试读取，不能再次提交原问题', async () => {
  const commands = [];
  let reject = true;
  const dock = await openDock({
    history(id) {
      if (id === 'session-a') return [question, answer];
      if (reject) throw new Error('offline');
      return [question, answer];
    },
    runs(command) {
      commands.push(command);
      return stateFor(command);
    },
  });
  try {
    await dock.select('对话 A');
    await click(actionButtons(dock.renderer, '2')[1]);
    assert.equal(inputs(dock.renderer).length, 0);
    reject = false;
    await click(dock.renderer.root.findAll(node => node.type === 'button' && visible(node) && node.children.includes('会话加载失败，点击重试'))[0]);
    assert.equal(visibleText(dock.renderer), '原问题\n原回答');
    assert.equal(commands.filter(command => command.action !== 'state').length, 1);
  } finally { await dock.close(); }
});

test('多条过程回复在完成后归到过程里，实时与历史复制都只返回总结', async () => {
  const segment = (messageId, delta) => [
    {type: 'TEXT_MESSAGE_START', role: 'assistant', messageId},
    {type: 'TEXT_MESSAGE_CONTENT', messageId, delta},
    {type: 'TEXT_MESSAGE_END', messageId},
  ];
  const start = {type: 'RUN_STARTED', rawEvent: {inline_activity: true}};
  const tool = [
    {type: 'TOOL_CALL_START', toolCallName: 'search_tools', toolCallId: 'query'},
    {type: 'TOOL_CALL_END', toolCallId: 'query'},
  ];
  const original = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  let copied;
  Object.defineProperty(globalThis, 'navigator', {configurable: true, value: {clipboard: {writeText: async text => { copied = text; }}}});
  try {
    for (const persisted of [true, false]) {
      for (const withTool of [true, false]) {
        const events = [
          start,
          ...segment('intro', '我先查询。'),
          ...(withTool ? tool : []),
          ...segment('progress', '查询完成。'),
          ...segment('draft', '已作废。'),
          {type: 'CUSTOM', name: 'assistant_text_retract', value: {message_id: 'draft'}},
          ...segment('answer', '共'),
          ...segment('answer', '两项。'),
          {type: 'RUN_FINISHED'},
        ];
        const dock = await openDock({
          history: persisted ? [question, {...answer,content: JSON.stringify(events)}] : [],
          runs: command => stateFor(command, persisted ? {} : {
            runs: [{id: 'r', client_id: 'c', status: 'completed', message: '原问题', created_at: Date.now()}],
            events: events.map((event, i) => ({run_id: 'r', seq: i + 1, event})),
          }),
        });
        try {
          await dock.select('对话 A');
          const {renderer} = dock;
          const buttons = () => renderer.root.findAll(node => node.type === 'button' && visible(node));
          const toggle = buttons().find(node => node.props['data-execution-plan-toggle']);
          assert.ok(toggle, '执行记录应可展开');
          assert.equal(toggle.props['aria-expanded'], false);
          copied = '';
          await click(buttons().filter(node => node.props['aria-label'] === '复制').at(-1));
          assert.equal(copied, '共两项。');
          await click(toggle);
          const notes = renderer.root.findAll(node => node.props.className === 'bk-activity-note' && visible(node));
          assert.deepEqual(notes.map(node => node.children[0].props.content), ['我先查询。', '查询完成。']);
        } finally { await dock.close(); }
      }
    }
  } finally {
    if (original) Object.defineProperty(globalThis, 'navigator', original);
    else delete globalThis.navigator;
  }
});
