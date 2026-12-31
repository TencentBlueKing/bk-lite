import assert from 'node:assert/strict';
import { readFile, readdir } from 'node:fs/promises';
import test from 'node:test';
import createDOMPurify from 'dompurify';
import { JSDOM } from 'jsdom';
import MarkdownIt from 'markdown-it';
import ts from 'typescript';

const projectRoot = new URL('../', import.meta.url);

async function readProjectFile(path) {
  return readFile(new URL(path, projectRoot), 'utf8');
}

async function loadTsModule(path) {
  const source = await readProjectFile(path);
  const output = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  return import(`data:text/javascript;base64,${Buffer.from(output).toString('base64')}#${Math.random()}`);
}

async function loadConversationManager(aiChatStream) {
  const source = await readProjectFile('src/context/conversation.tsx');
  const sourceFile = ts.createSourceFile(
    'conversation.tsx',
    source,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const managerDeclaration = sourceFile.statements.find(
    (statement) => ts.isClassDeclaration(statement)
      && statement.name?.text === 'ConversationManager',
  );
  assert.ok(managerDeclaration, 'ConversationManager declaration must exist');

  globalThis.__conversationAiChatStream = aiChatStream;
  const moduleSource = `
    const aiChatStream = (...args) => globalThis.__conversationAiChatStream(...args);
    ${managerDeclaration.getText(sourceFile)}
    export { ConversationManager };
  `;
  const compiled = ts.transpileModule(moduleSource, {
    compilerOptions: {
      module: ts.ModuleKind.ES2022,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText;

  return import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}#${Math.random()}`);
}

async function loadSanitizeMarkdownHtml(domPurify) {
  const source = await readProjectFile('src/app/conversation/page.tsx');
  const sourceFile = ts.createSourceFile(
    'page.tsx',
    source,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  const declaration = sourceFile.statements.find(
    (statement) => ts.isVariableStatement(statement)
      && statement.declarationList.declarations.some(
        (item) => ts.isIdentifier(item.name) && item.name.text === 'sanitizeMarkdownHtml',
      ),
  );
  assert.ok(declaration, 'sanitizeMarkdownHtml declaration must exist');

  globalThis.__conversationDOMPurify = domPurify;
  const moduleSource = `
    const DOMPurify = globalThis.__conversationDOMPurify;
    ${declaration.getText(sourceFile)}
    export { sanitizeMarkdownHtml };
  `;
  const compiled = ts.transpileModule(moduleSource, {
    compilerOptions: {
      module: ts.ModuleKind.ES2022,
      target: ts.ScriptTarget.ES2022,
    },
  }).outputText;

  return import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}#${Math.random()}`);
}

test('智能应用列表和搜索结果直接进入应用对话', async () => {
  const workbench = await readProjectFile('src/app/workbench/page.tsx');
  const search = await readProjectFile('src/app/search/page.tsx');
  const header = await readProjectFile('src/app/conversation/components/conversation-header.tsx');

  assert.match(workbench, /buildConversationHref\(\{ botId: item\.bot, nodeId: item\.node_id \}\)/);
  assert.match(search, /buildConversationHref\(\{ botId: item\.bot, nodeId: item\.node_id \}\)/);
  assert.doesNotMatch(header, /workbench\/detail/);
});

test('会话路由保留应用入口节点并正确编码', async () => {
  const source = await readProjectFile('src/utils/conversationRoute.ts');
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const routeModule = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);

  assert.equal(
    routeModule.buildConversationHref({
      botId: 7,
      sessionId: 'session/1',
      nodeId: 'mobile node',
    }),
    '/conversation?bot_id=7&session_id=session%2F1&node_id=mobile+node',
  );

  const applications = [{ node_id: 'mobile-a' }, { node_id: 'mobile-b' }];
  assert.equal(routeModule.selectConversationApplication(applications, 'mobile-b'), applications[1]);
  assert.equal(routeModule.selectConversationApplication(applications), undefined);
  assert.equal(routeModule.selectConversationApplication([applications[0]]), applications[0]);
});

test('会话缓存按账号、团队和应用入口隔离，登出只清理会话键', async () => {
  const source = await readProjectFile('src/utils/conversationCache.ts');
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const cacheModule = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);

  const aliceScope = cacheModule.buildSessionsCacheScope({
    accountId: 'domain:alice',
    teamId: 1,
    botId: 7,
    nodeId: 'mobile-a',
  });
  const bobScope = cacheModule.buildSessionsCacheScope({
    accountId: 'domain:bob',
    teamId: 1,
    botId: 7,
    nodeId: 'mobile-a',
  });
  assert.notEqual(aliceScope, bobScope);
  assert.match(aliceScope, /account=domain%3Aalice/);
  assert.equal(cacheModule.buildSessionsCacheScope({ accountId: 'domain:alice', botId: 7 }), 'unresolved');

  const values = new Map([
    [`bk_lite_sessions_cache:${aliceScope}`, '[]'],
    [`bk_lite_sidebar_scroll_position:${aliceScope}`, '12'],
    ['theme', 'dark'],
  ]);
  const storage = {
    get length() { return values.size; },
    key(index) { return [...values.keys()][index] ?? null; },
    removeItem(key) { values.delete(key); },
  };

  cacheModule.clearConversationSessionCache(storage);
  assert.deepEqual([...values.entries()], [['theme', 'dark']]);
});

test('全局会话清理会终止流并清空 LRU，取消信号传到 Tauri 底层', async () => {
  const manager = await readProjectFile('src/context/conversation.tsx');
  const botApi = await readProjectFile('src/api/bot.ts');
  const tauriProxy = await readProjectFile('src/utils/tauriApiProxy.ts');
  const rustProxy = await readProjectFile('src-tauri/src/api_proxy.rs');

  assert.match(manager, /clearAll\(\): void \{[\s\S]*controller\.abort\(\)[\s\S]*this\.sessions\.clear\(\)[\s\S]*this\.accessOrder = \[\]/);
  assert.match(manager, /new AbortController\(\)/);
  assert.match(manager, /aiChatStream\([\s\S]*\{ signal \}\)/);
  assert.match(botApi, /apiStream<AIChatEvent>\(endpoint, data, options\)/);
  assert.match(tauriProxy, /signal\?\.addEventListener\('abort', handleAbort/);
  assert.match(tauriProxy, /invoke\('cancel_stream'/);
  assert.match(rustProxy, /tokio::select![\s\S]*result = req_builder\.send\(\)/);
  assert.match(rustProxy, /connect_timeout\(Duration::from_secs\(15\)\)/);
  assert.match(rustProxy, /req_builder\.timeout\(Duration::from_secs\(60\)\)/);
});

test('会话页不猜测缺失的 Bot 或多入口节点', async () => {
  const page = await readProjectFile('src/app/conversation/page.tsx');
  const detail = await readProjectFile('src/app/workbench/detail/page.tsx');
  const search = await readProjectFile('src/app/search/page.tsx');

  assert.doesNotMatch(page, /get\('bot_id'\) \|\| ['"]32['"]/);
  assert.match(page, /selectConversationApplication\(applications, requestedNodeId\)/);
  assert.match(page, /buildSessionsCacheScope\(\{/);
  assert.match(page, /accountId: userInfo/);
  assert.match(page, /teamId: currentTeamId/);
  assert.match(detail, /selectConversationApplication\([\s\S]*requestedNodeId,/);
  assert.match(detail, /nodeId: botData\.node_id/);
  assert.doesNotMatch(search, /router\.push\(`\/conversation\?bot_id=/);
});

test('会话、工作台和搜索加载失败时保留明确重试入口', async () => {
  const conversation = await readProjectFile('src/app/conversation/page.tsx');
  const workbench = await readProjectFile('src/app/workbench/page.tsx');
  const search = await readProjectFile('src/app/search/page.tsx');

  assert.match(conversation, /messagesLoadFailed/);
  assert.match(conversation, /setMessagesReloadVersion/);
  assert.match(conversation, /!messagesLoadFailed && \(/);
  assert.match(workbench, /loadFailed[\s\S]*fetchApplications\(activeTab\)/);
  assert.match(search, /loadFailed[\s\S]*setConversationReloadVersion/);
  // OpsPilot 搜索页远程请求须确认后触发，不得输入防抖
  assert.match(search, /onSearch=\{submitSearch\}/);
  assert.match(search, /const \[keyword,\s*setKeyword\]/);
  assert.doesNotMatch(search, /setTimeout\(\(\)\s*=>\s*\{[\s\S]*searchWorkbenchApps/, '工作台搜索不得输入防抖请求');
  assert.match(search, /!keyword\.trim\(\)/);
});

test('翻译函数在重渲染之间保持稳定，避免会话详情重复请求', async () => {
  const translation = await readProjectFile('src/utils/i18n.ts');
  const conversation = await readProjectFile('src/app/conversation/page.tsx');

  assert.match(translation, /import \{ useCallback \} from 'react';/);
  assert.match(translation, /const t = useCallback\([\s\S]*?\}, \[intl\]\);/);
  assert.match(conversation, /\}, \[botId, requestedNodeId, t\]\);/);
});

test('搜索应用卡和返回操作可通过语义化按钮访问', async () => {
  const search = await readProjectFile('src/app/search/page.tsx');

  assert.match(search, /<button\s+type="button"\s+key=\{item\.id\}/);
  assert.match(search, /aria-label=\{t\('common\.back'\)\}/);
  assert.match(search, /min-h-11 min-w-11/);
  assert.match(search, /getAppTagColor\(tag\)/);
  assert.match(search, /backgroundColor: tagColor\.bg/);
});

test('智能应用、对话和我的页面共用一级标题样式', async () => {
  const profile = await readProjectFile('src/app/profile/page.tsx');
  const pageHeader = await readProjectFile('src/components/mobile-page-header/index.tsx');
  const pageHeaderStyles = await readProjectFile('src/components/mobile-page-header/index.module.css');
  const conversationHeader = await readProjectFile('src/app/conversation/components/conversation-header.tsx');
  const safeHeader = await readProjectFile('src/components/mobile-safe-header/index.tsx');
  const safeHeaderStyles = await readProjectFile('src/components/mobile-safe-header/index.module.css');

  assert.match(profile, /<h1 className=\{styles\.pageTitle\}>\{t\('navigation\.profile'\)\}<\/h1>/);
  assert.doesNotMatch(profile, /MobilePageHeader/);
  assert.doesNotMatch(profile, /text-2xl[^\n]*navigation\.profile/);
  assert.match(profile, /OrganizationSwitcher variant="inline"/);
  assert.match(pageHeader, /import MobileSafeHeader/);
  assert.match(conversationHeader, /import MobileSafeHeader/);
  assert.match(pageHeader, /<MobileSafeHeader/);
  assert.match(conversationHeader, /<MobileSafeHeader/);
  assert.match(safeHeader, /styles\.content/);
  assert.match(safeHeaderStyles, /padding-top:\s*var\(--safe-area-inset-top\)/);
  assert.match(safeHeaderStyles, /min-height:\s*var\(--mobile-header-height\)/);
  assert.match(pageHeader, /searchType\?: SearchType/);
  assert.match(pageHeader, /searchEntry\?:/);
  assert.match(pageHeader, /showTabSearchEntry/);
  assert.match(pageHeader, /!showTabSearchEntry && searchType/);
  assert.match(pageHeader, /styles\.leading[\s\S]*styles\.titleGroup[\s\S]*styles\.actions/);
  assert.match(pageHeaderStyles, /grid-template-columns:\s*minmax\(0, 1fr\) auto minmax\(0, 1fr\)/);
  assert.match(pageHeader, /const hideTitle = showOrgTrigger/);
  assert.match(pageHeaderStyles, /headerContentTabRoot/);
  assert.match(pageHeaderStyles, /titleGroupSrOnly/);
  assert.match(pageHeaderStyles, /headerContentTabRootWithSearch/);
  assert.match(pageHeaderStyles, /\.searchEntry\s*\{/);
});

test('主页面壳层在 iOS 安全区内固定占满且不产生根滚动', async () => {
  const globals = await readProjectFile('src/styles/globals.css');
  const shell = await readProjectFile('src/components/mobile-tab-shell/index.module.css');

  assert.match(globals, /html,\s*body\s*\{[^}]*overflow:\s*hidden;/s);
  assert.match(shell, /\.shell\s*\{[^}]*position:\s*fixed;[^}]*inset:\s*0;/s);
  assert.doesNotMatch(shell, /\.shell\s*\{[^}]*height:\s*100%;/s);
  assert.match(shell, /padding-right:\s*var\(--safe-area-inset-right\)/);
  assert.match(shell, /padding-left:\s*var\(--safe-area-inset-left\)/);
});

test('原生 App 禁用页面缩放，H5 保留缩放且只在 Tauri 拦截缩放手势', async () => {
  const layout = await readProjectFile('src/app/layout.tsx');
  const providers = await readProjectFile('src/app/app-providers.tsx');
  const viewportZoom = await readProjectFile('src/utils/viewportZoom.ts');
  const rustEntry = await readProjectFile('src-tauri/src/lib.rs');
  const compiled = ts.transpileModule(viewportZoom, {
    compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const viewportZoomModule = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);

  assert.match(layout, /BK_MOBILE_BUILD_TARGET === 'tauri'/);
  assert.match(layout, /maximumScale:\s*1/);
  assert.match(layout, /userScalable:\s*false/);
  assert.match(providers, /useEffect\(\(\) => applyNativeViewportZoomPolicy\(\), \[\]\)/);
  assert.match(viewportZoom, /'__TAURI_INTERNALS__' in window/);
  assert.match(viewportZoom, /maximum-scale=1/);
  assert.match(viewportZoom, /user-scalable=no/);
  assert.doesNotMatch(providers, /preventZoom|preventDoubleTapZoom|preventGestureZoom/);
  assert.doesNotMatch(providers, /document\.addEventListener\((?:'|")(?:touchstart|touchend|gesturestart)/);
  assert.match(viewportZoom, /document\.addEventListener\('touchstart', preventPinchZoom/);
  assert.match(viewportZoom, /document\.addEventListener\('touchend', preventDoubleTapZoom/);
  assert.match(viewportZoom, /document\.addEventListener\('gesturestart', preventGestureZoom/);
  assert.match(rustEntry, /pinchGestureRecognizer/);
  assert.match(rustEntry, /setEnabled:\s*false/);
  assert.match(rustEntry, /setMinimumZoomScale:\s*1\.0/);
  assert.match(rustEntry, /setMaximumZoomScale:\s*1\.0/);
  assert.match(rustEntry, /PageLoadEvent::Finished/);
  assert.match(rustEntry, /apply_native_page_zoom_policy\(&main_webview\)/);

  const originalContent = 'width=device-width, initial-scale=1, viewport-fit=cover';
  let viewportContent = originalContent;
  let viewportQueryCount = 0;
  const listeners = new Map();
  const removedListeners = new Map();
  const viewportElement = {
    getAttribute: (name) => (name === 'content' ? viewportContent : null),
    setAttribute: (name, value) => {
      if (name === 'content') viewportContent = value;
    },
  };
  const previousWindow = globalThis.window;
  const previousDocument = globalThis.document;

  try {
    globalThis.window = {};
    globalThis.document = {
      querySelector: () => {
        viewportQueryCount += 1;
        return viewportElement;
      },
      addEventListener: (type, handler) => listeners.set(type, handler),
      removeEventListener: (type, handler) => removedListeners.set(type, handler),
    };
    viewportZoomModule.applyNativeViewportZoomPolicy()();
    assert.equal(viewportQueryCount, 0);
    assert.equal(viewportContent, originalContent);
    assert.equal(listeners.size, 0);

    globalThis.window = { __TAURI_INTERNALS__: {} };
    const restoreViewport = viewportZoomModule.applyNativeViewportZoomPolicy();
    assert.equal(viewportQueryCount, 1);
    assert.match(viewportContent, /maximum-scale=1/);
    assert.match(viewportContent, /user-scalable=no/);

    let pinchPrevented = false;
    listeners.get('touchstart')({
      touches: [{}, {}],
      preventDefault: () => { pinchPrevented = true; },
    });
    assert.equal(pinchPrevented, true);

    let doubleTapPreventCount = 0;
    const doubleTapEvent = { preventDefault: () => { doubleTapPreventCount += 1; } };
    listeners.get('touchend')(doubleTapEvent);
    listeners.get('touchend')(doubleTapEvent);
    assert.equal(doubleTapPreventCount, 1);

    let gesturePrevented = false;
    listeners.get('gesturestart')({ preventDefault: () => { gesturePrevented = true; } });
    assert.equal(gesturePrevented, true);

    restoreViewport();
    assert.equal(viewportContent, originalContent);
    assert.equal(removedListeners.get('touchstart'), listeners.get('touchstart'));
    assert.equal(removedListeners.get('touchend'), listeners.get('touchend'));
    assert.equal(removedListeners.get('gesturestart'), listeners.get('gesturestart'));
  } finally {
    if (previousWindow === undefined) delete globalThis.window;
    else globalThis.window = previousWindow;
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
  }
});

test('主页面头部与底栏背景连续覆盖 iOS 安全区', async () => {
  const layout = await readProjectFile('src/app/layout.tsx');
  const header = await readProjectFile('src/components/mobile-safe-header/index.module.css');
  const shell = await readProjectFile('src/components/mobile-tab-shell/index.module.css');
  const globals = await readProjectFile('src/styles/globals.css');
  const variables = await readProjectFile('src/styles/variables.css');

  assert.match(layout, /export const viewport:\s*Viewport\s*=\s*\{[\s\S]*viewportFit:\s*'cover'/);
  assert.doesNotMatch(layout, /<meta\s+name="viewport"/);
  assert.doesNotMatch(globals, /body\s*\{[^}]*padding-(?:top|bottom):\s*var\(--safe-area-inset-/s);
  assert.match(header, /padding-top:\s*var\(--safe-area-inset-top\)/);
  assert.match(header, /background:\s*var\(--color-page-header-bg\)/);
  assert.match(shell, /padding-bottom:\s*max\(6px, var\(--safe-area-inset-bottom\)\)/);
  assert.match(shell, /\.bottomNav\s*\{[^}]*background:\s*var\(--color-bottom-nav-bg\)/s);
  assert.equal((variables.match(/--mobile-header-height:\s*48px/g) || []).length, 2);
  assert.equal((variables.match(/--color-app-chrome-bg:\s*var\(--color-background-body\)/g) || []).length, 2);
  assert.equal((variables.match(/--color-page-header-bg:\s*var\(--color-bg\)/g) || []).length, 2);
  assert.equal((variables.match(/--color-bottom-nav-bg:\s*var\(--color-bg\)/g) || []).length, 2);
  assert.equal((variables.match(/--color-page-header-bg:/g) || []).length, 2);
  assert.equal((variables.match(/--color-bottom-nav-bg:/g) || []).length, 2);
});

test('iOS 关闭 WKWebView 原生自动 inset，安全区只由 CSS 管理', async () => {
  const cargo = await readProjectFile('src-tauri/Cargo.toml');
  const rustEntry = await readProjectFile('src-tauri/src/lib.rs');

  assert.match(
    cargo,
    /\[target\.'cfg\(target_os = "ios"\)'\.dependencies\][\s\S]*tauri-plugin-ios-webview-insets\s*=\s*"=0\.1\.0"/,
  );
  assert.match(rustEntry, /#\[cfg\(target_os = "ios"\)\][\s\S]*\.plugin\(tauri_plugin_ios_webview_insets::init\(\)\)/);
});

test('二级页面共用可回退到安全父页的返回语义', async () => {
  const providers = await readProjectFile('src/app/app-providers.tsx');
  const navigation = await readProjectFile('src/navigation/mobile-back.tsx');
  const pageHeader = await readProjectFile('src/components/mobile-page-header/index.tsx');
  const conversations = await readProjectFile('src/app/conversations/page.tsx');
  const search = await readProjectFile('src/app/search/page.tsx');
  const appDetail = await readProjectFile('src/app/workbench/detail/page.tsx');
  const account = await readProjectFile('src/app/profile/accountDetails/page.tsx');
  const conversationDetail = await readProjectFile('src/app/conversation/page.tsx');

  assert.match(providers, /<MobileNavigationProvider>/);
  assert.match(navigation, /routeHistoryRef/);
  assert.match(navigation, /router\.back\(\)/);
  assert.match(navigation, /router\.replace\(fallbackHref\)/);
  assert.match(navigation, /onBeforeBack\?\.\(\)/);
  assert.match(pageHeader, /onBeforeBack\?: \(\) => boolean/);
  assert.match(pageHeader, /useMobileBack\(\{\s*fallbackHref: backHref \|\| '\/workbench',\s*onBeforeBack,\s*\}\)/);
  assert.match(conversations, /backHref="\/workbench"/);
  assert.match(search, /useMobileBack\(\{ fallbackHref \}\)/);
  assert.match(appDetail, /fallbackHref: '\/workbench'/);
  assert.match(appDetail, /onBeforeBack: dismissAvatar/);
  assert.match(account, /useMobileBack\(\{ fallbackHref: '\/profile' \}\)/);

  for (const page of [search, appDetail, account]) {
    assert.doesNotMatch(page, /router\.back\(\)/);
  }
  assert.doesNotMatch(conversationDetail, /useMobileBack/);
});

test('会话页 replace 补 session_id 时返回栈替换当前项而不是再推一层', async () => {
  const conversation = await readProjectFile('src/app/conversation/page.tsx');
  const navigation = await readProjectFile('src/navigation/mobile-back.tsx');
  const {
    EMPTY_MOBILE_ROUTE_HISTORY,
    mobileRouteLocation,
    reduceMobileRouteHistory,
  } = await loadTsModule('src/navigation/route-stack.ts');

  const sidebar = await readProjectFile('src/app/conversation/components/conversation-sidebar.tsx');
  const { markNextMobileReplace, consumeMobileReplaceIntent } = await loadTsModule('src/navigation/replace-intent.ts');

  assert.match(conversation, /router\.replace\(newUrl\)/);
  assert.match(conversation, /markNextMobileReplace\(newUrl\)/);
  assert.match(sidebar, /markNextMobileReplace\(nextHref\)/);
  assert.match(navigation, /markNextMobileReplace/);
  assert.match(navigation, /consumeMobileReplaceIntent\(location\)/);
  assert.doesNotMatch(navigation, /history\.pushState\s*=/);
  assert.doesNotMatch(navigation, /history\.replaceState\s*=/);
  assert.doesNotMatch(navigation, /historyReplacePendingRef/);
  assert.match(navigation, /useLayoutEffect/);

  markNextMobileReplace('/conversation?session_id=session-1&bot_id=7');
  assert.equal(consumeMobileReplaceIntent('/conversation?bot_id=7&session_id=session-1'), true);
  assert.equal(consumeMobileReplaceIntent('/conversation?bot_id=7&session_id=session-1'), false);

  const workbench = mobileRouteLocation('/workbench');
  const withoutSession = mobileRouteLocation('/conversation', '?bot_id=7');
  const withSession = mobileRouteLocation('/conversation', '?bot_id=7&session_id=session-1');

  let history = reduceMobileRouteHistory(EMPTY_MOBILE_ROUTE_HISTORY, workbench, { popState: false });
  history = reduceMobileRouteHistory(history, withoutSession, { popState: false });
  assert.deepEqual(history.entries.slice(0, history.index + 1), [workbench, withoutSession]);

  history = reduceMobileRouteHistory(history, withSession, { popState: false, replace: true });
  assert.deepEqual(history.entries.slice(0, history.index + 1), [workbench, withSession]);

  history = reduceMobileRouteHistory(history, workbench, { popState: true, popDirection: 'back' });
  assert.deepEqual(history.entries.slice(0, history.index + 1), [workbench]);

  let pushed = reduceMobileRouteHistory(EMPTY_MOBILE_ROUTE_HISTORY, workbench, { popState: false });
  pushed = reduceMobileRouteHistory(pushed, withoutSession, { popState: false });
  pushed = reduceMobileRouteHistory(pushed, withSession, { popState: false });
  assert.deepEqual(pushed.entries.slice(0, pushed.index + 1), [workbench, withoutSession, withSession]);
});

test('iOS 容器按路由启停 WKWebView 原生边缘返回手势', async () => {
  const cargo = await readProjectFile('src-tauri/Cargo.toml');
  const rustEntry = await readProjectFile('src-tauri/src/lib.rs');
  const navigation = await readProjectFile('src/navigation/mobile-back.tsx');
  const routeStack = await readProjectFile('src/navigation/route-stack.ts');

  assert.match(
    cargo,
    /objc2\s*=\s*"=0\.6\.4"/,
  );
  assert.match(rustEntry, /#\[cfg\(target_os = "ios"\)\][\s\S]*get_webview_window\("main"\)/);
  assert.match(rustEntry, /setAllowsBackForwardNavigationGestures:\s*enabled/);
  assert.match(rustEntry, /set_back_forward_navigation_gestures/);
  assert.match(rustEntry, /apply_back_forward_navigation_gestures\(&main_webview, false\)/);

  assert.match(navigation, /export function shouldEnableNativeBackGesture/);
  assert.match(navigation, /pathname === '\/conversation' \|\| ROOT_ROUTES\.has\(pathname\)/);
  assert.match(navigation, /pathname === '\/conversations'/);
  assert.match(navigation, /pathname === '\/search'/);
  for (const routePrefix of ['/todo/', '/monitor/', '/assets/', '/workbench/', '/profile/']) {
    assert.ok(navigation.includes(`pathname.startsWith('${routePrefix}')`));
  }
  for (const rootRoute of ['/todo', '/monitor', '/assets', '/workbench', '/profile']) {
    assert.ok(routeStack.includes(`'${rootRoute}'`));
  }

  assert.match(navigation, /import\('@tauri-apps\/api\/core'\)/);
  assert.match(navigation, /invoke\('set_back_forward_navigation_gestures', \{ enabled \}\)/);
});

test('搜索与二级详情页统一使用 iOS 安全区头部', async () => {
  const search = await readProjectFile('src/app/search/page.tsx');
  const account = await readProjectFile('src/app/profile/accountDetails/page.tsx');
  const appDetail = await readProjectFile('src/app/workbench/detail/page.tsx');

  for (const page of [search, account, appDetail]) {
    assert.match(page, /import MobileSafeHeader from '@\/components\/mobile-safe-header';/);
    assert.match(page, /<MobileSafeHeader/);
  }

  assert.doesNotMatch(search, /\{\/\* 顶部搜索栏 \*\/\}[\s\S]*?<div className="bg-\[var\(--color-bg\)\] border-b/);
});

test('一级页面标题统一使用稍小的排版 token', async () => {
  const pageHeaderStyles = await readProjectFile('src/components/mobile-page-header/index.module.css');
  const variables = await readProjectFile('src/styles/variables.css');

  assert.match(pageHeaderStyles, /font-size:\s*var\(--mobile-page-title-font-size\)/);
  assert.equal((variables.match(/--mobile-page-title-font-size:\s*var\(--font-size-title\)/g) || []).length, 2);
});

test('外层历史对话列表保留真实最近活跃时间', async () => {
  const conversations = await readProjectFile('src/app/conversations/page.tsx');
  const time = await readProjectFile('src/app/conversations/session-time.ts');
  const accountTime = await readProjectFile('src/platform/preferences/dateTime.ts');

  assert.match(conversations, /session\.updated_at \|\| session\.created_at/);
  assert.match(conversations, /formatSessionActivity/);
  assert.match(time, /formatAccountActivity/);
  assert.match(accountTime, /Intl\.DateTimeFormat/);
  assert.match(accountTime, /timeZone:\s*normalizeAccountTimezone/);
});

test('Mobile 会话列表使用独立分页接口', async () => {
  const api = await readProjectFile('src/api/bot.ts');

  assert.match(api, /interface MobileSessionPage\s*\{[\s\S]*count:\s*number;[\s\S]*items:\s*SessionItem\[\]/);
  assert.match(api, /page\?:\s*number/);
  assert.match(api, /page_size\?:\s*number/);
  assert.match(api, /chat_application\/mobile_sessions\//);
  assert.doesNotMatch(api, /entry_type:\s*'mobile'/);
});

test('Mobile 会话分页追加会去重并按总数判断是否还有下一页', async () => {
  const source = await readProjectFile('src/utils/sessionPagination.ts');
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const pagination = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);
  const firstPage = [
    { session_id: 'session-2', title: '二' },
    { session_id: 'session-1', title: '一' },
  ];
  const nextPage = [
    { session_id: 'session-1', title: '重复的一' },
    { session_id: 'session-0', title: '零' },
  ];

  assert.deepEqual(
    pagination.mergeSessionItems(firstPage, nextPage).map((item) => item.session_id),
    ['session-2', 'session-1', 'session-0'],
  );
  assert.equal(pagination.hasMoreSessions(firstPage, 3), true);
  assert.equal(pagination.hasMoreSessions(firstPage, 2), false);
  assert.equal(pagination.shouldShowSessionPagination(2, 2), false);
  assert.equal(pagination.shouldShowSessionPagination(21, 20), true);
  assert.equal(pagination.shouldShowSessionPagination(null, 19), false);
  assert.equal(pagination.shouldShowSessionPagination(null, 20), true);
});

test('会话页、侧栏和搜索按页加载 Mobile 会话', async () => {
  const conversations = await readProjectFile('src/app/conversations/page.tsx');
  const sidebar = await readProjectFile('src/app/conversation/components/conversation-sidebar.tsx');
  const search = await readProjectFile('src/app/search/page.tsx');

  for (const source of [conversations, sidebar, search]) {
    assert.match(source, /getMobileSessions/);
    assert.match(source, /page_size:\s*MOBILE_SESSION_PAGE_SIZE/);
    assert.match(source, /response\.data\?\.items/);
    assert.match(source, /<InfiniteScroll/);
    assert.match(source, /mergeSessionItems/);
  }
});

test('外层历史对话用真实应用身份区分入口', async () => {
  const conversations = await readProjectFile('src/app/conversations/page.tsx');
  const styles = await readProjectFile('src/app/conversations/page.module.css');
  const types = await readProjectFile('src/types/conversation.ts');

  assert.match(types, /app_id\?: number \| null/);
  assert.match(types, /app_name\?: string/);
  assert.match(types, /app_tags\?: string\[\]/);
  assert.match(conversations, /getAvatar\(session\.app_id\)/);
  assert.match(conversations, /session\.app_name/);
  assert.match(conversations, /session\.app_tags/);
  assert.match(conversations, /getAppTagLabel/);
  assert.doesNotMatch(conversations, /RightOutline/);
  assert.doesNotMatch(styles, /\.sessionArrow/);
});

test('对话抽屉按当前应用加载真实会话并支持真实标题搜索', async () => {
  const sidebar = await readProjectFile('src/app/conversation/components/conversation-sidebar.tsx');
  const sessionsCache = await readProjectFile('src/app/conversation/hooks/useSessionsCache.ts');
  const search = await readProjectFile('src/app/search/page.tsx');

  assert.match(sidebar, /getMobileSessions\(\{\s*bot_id: Number\(currentBotId\),\s*node_id: currentNodeId,[\s\S]*page_size: MOBILE_SESSION_PAGE_SIZE/);
  assert.match(sidebar, /session\.title/);
  assert.match(sidebar, /session\.updated_at \|\| session\.created_at/);
  assert.match(sidebar, /formatSessionActivity/);
  assert.match(sidebar, /<time[^>]*dateTime=\{activityTime\}/);
  assert.match(sessionsCache, /SESSIONS_CACHE_SCHEMA_VERSION = 2/);
  assert.match(sessionsCache, /version: SESSIONS_CACHE_SCHEMA_VERSION/);
  assert.doesNotMatch(search, /mockChatData/);
  assert.match(search, /getMobileSessions\([\s\S]*page_size: MOBILE_SESSION_PAGE_SIZE[\s\S]*signal: controller\.signal/);
});

test('对话抽屉一次打开只自动加载一次且返回应用入口位于搜索之前', async () => {
  const sidebar = await readProjectFile('src/app/conversation/components/conversation-sidebar.tsx');

  assert.match(sidebar, /requestGenerationRef/);
  assert.match(sidebar, /requestAbortRef/);
  assert.match(sidebar, /getMobileSessions\([\s\S]*signal: abortController\.signal/);
  assert.match(sidebar, /requestGeneration !== requestGenerationRef\.current/);

  const appsEntryIndex = sidebar.indexOf("router.push('/workbench')");
  const searchIndex = sidebar.indexOf('<SearchBar');
  assert.ok(appsEntryIndex >= 0 && appsEntryIndex < searchIndex);
  assert.doesNotMatch(sidebar, /t\('chat\.currentApp'\)/);
});

test('历史消息内容兼容服务端返回的字符串、数组、对象和数字', async () => {
  const source = await readProjectFile('src/app/conversation/utils/historyContent.ts');
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const historyContentModule = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);

  assert.equal(historyContentModule.toHistoryContentText('hello'), 'hello');
  assert.equal(historyContentModule.toHistoryContentText(1), '1');
  assert.equal(historyContentModule.toHistoryContentText([{ type: 'message', message: 'hello' }]), '[{"type":"message","message":"hello"}]');
  assert.equal(historyContentModule.toHistoryContentText({ message: 'hello' }), '{"message":"hello"}');
  assert.equal(historyContentModule.toHistoryContentText(null), '');
});

test('移动端接入会话删除接口并保留二次确认', async () => {
  const api = await readProjectFile('src/api/bot.ts');
  const deletionHook = await readProjectFile('src/app/conversation/hooks/useSessionDeletion.ts');
  const sidebar = await readProjectFile('src/app/conversation/components/conversation-sidebar.tsx');
  const conversations = await readProjectFile('src/app/conversations/page.tsx');

  assert.match(api, /delete_session_history/);
  assert.match(deletionHook, /ActionSheet\.show/);
  assert.match(deletionHook, /Dialog\.confirm/);
  assert.match(deletionHook, /deleteSessionHistory\(nodeId, session\.session_id\)/);
  assert.match(deletionHook, /conversationManager\.clearSession\(session\.session_id\)/);
  assert.match(deletionHook, /onDeleted\(session\)/);
  assert.match(sidebar, /useSessionDeletion/);
  assert.match(conversations, /<SwipeAction/);
  assert.match(conversations, /rightActions=\{session\.node_id/);
  assert.match(conversations, /useSessionDeletion/);
  assert.match(conversations, /handleSessionDeleted[\s\S]*await loadSessions\(\)/);
  assert.match(sidebar, /handleSessionDeleted[\s\S]*await fetchSessions\(\)/);
  assert.doesNotMatch(sidebar, /deleteSessionHistory|Dialog\.confirm|ActionSheet\.show/);
  assert.doesNotMatch(conversations, /deleteSessionHistory|Dialog\.confirm|ActionSheet\.show/);
  assert.match(conversations, /aria-label=\{t\('chat\.conversationActions'\)\}/);
});

test('新增对话交互文案保持中英文键一致', async () => {
  const zh = JSON.parse(await readProjectFile('src/locales/zh.json'));
  const en = JSON.parse(await readProjectFile('src/locales/en.json'));
  const keys = [
    'currentApp',
    'conversationHistory',
    'openConversationHistory',
    'closeConversationHistory',
    'newConversation',
    'deleteConversation',
    'deleteConversationConfirm',
    'deleteConversationSuccess',
    'deleteConversationFailed',
    'deleteRunningConversation',
  ];

  for (const key of keys) {
    assert.equal(typeof zh.chat[key], 'string');
    assert.equal(typeof en.chat[key], 'string');
  }
});

test('会话页使用可视视口固定壳层而不是让键盘顶起整页', async () => {
  const layout = await readProjectFile('src/app/layout.tsx');
  const page = await readProjectFile('src/app/conversation/page.tsx');
  const header = await readProjectFile('src/app/conversation/components/conversation-header.tsx');
  const safeHeaderStyles = await readProjectFile('src/components/mobile-safe-header/index.module.css');
  const viewportHook = await readProjectFile('src/app/conversation/hooks/useVisualViewport.ts');
  const customInput = await readProjectFile('src/app/conversation/components/custom-input.tsx');
  const globals = await readProjectFile('src/styles/globals.css');
  const androidManifestPatch = await readProjectFile('scripts/patch-android-manifest.mjs');
  const androidBuildShell = await readProjectFile('scripts/android-build.sh');
  const androidBuildBatch = await readProjectFile('scripts/android-build.bat');

  assert.match(layout, /interactiveWidget:\s*'resizes-content'/);
  assert.match(viewportHook, /window\.visualViewport/);
  assert.match(viewportHook, /addEventListener\('resize'/);
  assert.match(viewportHook, /addEventListener\('scroll'/);
  assert.match(viewportHook, /offsetTop/);
  assert.match(viewportHook, /isKeyboardOpen/);
  assert.match(page, /useVisualViewport/);
  assert.match(page, /fixed left-0 top-0/);
  assert.match(page, /top: visualViewport\.offsetTop/);
  assert.match(page, /height: visualViewport\.height/);
  assert.doesNotMatch(page, /visualViewportHeight.*safe-area-inset/s);
  assert.doesNotMatch(page, /calc\(100dvh - var\(--safe-area-inset-top\)/);
  assert.match(page, /visualViewport\.isKeyboardOpen/);
  assert.match(page, /'max\(8px, var\(--safe-area-inset-bottom\)\)'/);
  assert.doesNotMatch(page, /bg-\[var\(--color-background-body\)\][^\n]*pb-4/);
  assert.match(header, /<MobileSafeHeader/);
  assert.match(safeHeaderStyles, /safe-area-inset-top/);
  assert.match(customInput, /ios-focus-stable/);
  assert.match(globals, /ios-input-focus-stable/);
  assert.match(globals, /\.ios-focus-stable textarea:focus/);
  assert.match(page, /min-h-0/);
  assert.match(page, /scrollbar-hide/);
  assert.doesNotMatch(page, /className="custom-scrollbar"/);
  assert.match(androidManifestPatch, /android:windowSoftInputMode="adjustResize"/);
  assert.match(androidBuildShell, /node scripts\/patch-android-manifest\.mjs/);
  assert.match(androidBuildBatch, /node scripts\\patch-android-manifest\.mjs/);
});

test('会话页使用连续画布并只抬升输入控件', async () => {
  const page = await readProjectFile('src/app/conversation/page.tsx');
  const header = await readProjectFile('src/app/conversation/components/conversation-header.tsx');
  const safeHeaderStyles = await readProjectFile('src/components/mobile-safe-header/index.module.css');
  const customInput = await readProjectFile('src/app/conversation/components/custom-input.tsx');
  const variables = await readProjectFile('src/styles/variables.css');

  assert.match(page, /fixed left-0 top-0[^\n]*bg-\[var\(--color-background-body\)\]/);
  assert.match(header, /<MobileSafeHeader/);
  assert.match(safeHeaderStyles, /background:\s*var\(--color-page-header-bg\)/);
  assert.match(customInput, /<div className="pt-2 mr-2 relative bg-transparent">/);
  assert.match(customInput, /ios-focus-stable[^\n]*border border-\[var\(--color-border-2\)\]/);
  assert.match(customInput, /boxShadow: 'var\(--shadow-composer\)'/);
  assert.doesNotMatch(customInput, /rounded-2xl pt-4 mr-2 relative bg-\[var\(--color-bg\)\]/);
  assert.match(variables, /--shadow-composer: 0 1px 3px rgba\(16, 24, 40, 0\.08\);/);
  assert.match(variables, /--shadow-composer: 0 1px 3px rgba\(0, 0, 0, 0\.28\);/);
});

test('移动端根壳层与 iOS 上下安全区共用连续画布背景', async () => {
  const tabShell = await readProjectFile('src/components/mobile-tab-shell/index.module.css');
  const globals = await readProjectFile('src/styles/globals.css');

  assert.match(tabShell, /\.shell\s*\{[^}]*background:\s*var\(--color-background-body\)/s);
  assert.match(globals, /html,\s*body\s*\{[^}]*background(?:-color)?:\s*var\(--color-background-body\)/s);
});

test('底部导航使用高对比实色选中图标与克制的按压反馈', async () => {
  const tabShell = await readProjectFile('src/components/mobile-tab-shell/index.module.css');

  // 选中态：图标用 primary 色，浅底落在 Inner；不要给图标刷实色 background。
  assert.match(tabShell, /\.navItemActive \.navIcon\s*\{[^}]*color:\s*var\(--color-primary\)/s);
  assert.match(tabShell, /\.navItemActive \.navItemInner\s*\{[^}]*background:\s*var\(--color-primary-bg\)/s);
  assert.doesNotMatch(tabShell, /\.navItemActive \.navIcon\s*\{[^}]*background:/s);
  assert.doesNotMatch(tabShell, /\.navItem:active \.navIcon\s*\{[^}]*background:/s);
  assert.match(tabShell, /\.navItem:active\s*\{[^}]*opacity:\s*0\.78/s);
  assert.match(tabShell, /\.navIcon\s*\{[^}]*font-size:\s*20px/s);
});

test('会话侧栏使用 transform 跟手推移主页面', async () => {
  const shell = await readProjectFile('src/app/conversation/components/conversation-drawer-shell.tsx');
  const sidebar = await readProjectFile('src/app/conversation/components/conversation-sidebar.tsx');
  const styles = await readProjectFile('src/app/conversation/components/conversation-drawer-shell.module.css');

  assert.doesNotMatch(shell, /(?:^|\s)-?translate-x-(?:0|full)(?:\s|$)/m);
  assert.match(shell, /transform: `translate3d\(\$\{offset\}px, 0, 0\)`/);
  assert.match(shell, /Math\.abs\(deltaX\) > Math\.abs\(deltaY\) \* 1\.15/);
  assert.match(shell, /shouldOpenConversationDrawer/);
  assert.match(shell, /querySelector<HTMLElement>\('aside'\)/);
  assert.doesNotMatch(shell, /querySelector<HTMLElement>\('button:not/);
  assert.match(sidebar, /tabIndex=\{-1\}/);
  assert.match(sidebar, /focus:outline-none/);
  assert.match(styles, /touch-action:\s*pan-y/);
  assert.match(styles, /prefers-reduced-motion:\s*reduce/);
});

test('Android Manifest 平台配置补丁可重复执行', async () => {
  const { applyMobilePlatformSettings } = await import(new URL('scripts/patch-android-manifest.mjs', projectRoot));
  const source = `<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <uses-permission android:name="android.permission.INTERNET" />
    <application android:label="BK-Lite">
        <activity android:name=".MainActivity" android:exported="true">
        </activity>
    </application>
</manifest>`;
  const patched = applyMobilePlatformSettings(source);

  assert.match(patched, /android:windowSoftInputMode="adjustResize"/);
  assert.match(patched, /android\.permission\.RECORD_AUDIO/);
  assert.match(patched, /android:allowBackup="false"/);
  assert.match(patched, /android:fullBackupContent="@xml\/backup_rules"/);
  assert.match(patched, /android:dataExtractionRules="@xml\/data_extraction_rules"/);
  assert.equal(applyMobilePlatformSettings(patched), patched);
});

test('移动端麦克风权限声明完整且 Android 只授权音频资源', async () => {
  const mainActivity = await readProjectFile('src-tauri/android/app/src/main/java/org/bklite/mobile/MainActivity.kt');
  const secureCredentials = await readProjectFile('src-tauri/android/app/src/main/java/org/bklite/mobile/SecureCredentialsPlugin.kt');
  const iosInfo = await readProjectFile('src-tauri/Info.ios.plist');
  const iosConfig = JSON.parse(await readProjectFile('src-tauri/tauri.ios.conf.json'));
  const iosInfoEnglish = await readProjectFile('src-tauri/infoplist/en.lproj/InfoPlist.strings');
  const iosInfoSimplifiedChinese = await readProjectFile('src-tauri/infoplist/zh-Hans.lproj/InfoPlist.strings');
  const androidPatch = await readProjectFile('scripts/patch-android-manifest.mjs');
  const legacyBackupRules = await readProjectFile('src-tauri/android/app/src/main/res/xml/backup_rules.xml');
  const extractionRules = await readProjectFile('src-tauri/android/app/src/main/res/xml/data_extraction_rules.xml');

  assert.match(iosInfo, /NSMicrophoneUsageDescription/);
  assert.match(iosInfo, /BK-Lite needs microphone access/);
  assert.equal(iosConfig.bundle?.resources?.['infoplist/**'], './');
  assert.match(iosInfoEnglish, /"NSMicrophoneUsageDescription"\s*=\s*"BK-Lite needs microphone access/);
  assert.match(iosInfoSimplifiedChinese, /"NSMicrophoneUsageDescription"\s*=\s*"BK-Lite 需要使用麦克风/);
  assert.match(androidPatch, /android\.permission\.RECORD_AUDIO/);
  assert.match(mainActivity, /grant\(AUDIO_CAPTURE_RESOURCES\)/);
  assert.doesNotMatch(mainActivity, /grant\(request\.resources\)/);
  assert.match(mainActivity, /pendingWebPermissionRequest\?\.deny\(\)/);
  assert.doesNotMatch(secureCredentials, /\.apply\(\)/);
  assert.equal(secureCredentials.match(/\.commit\(\)/g)?.length, 2);
  assert.match(secureCredentials, /if \(!committed\)[\s\S]*throw IllegalStateException/);
  assert.match(legacyBackupRules, /exclude domain="sharedpref" path="\."/);
  assert.match(extractionRules, /<device-transfer>/);
  assert.match(extractionRules, /exclude domain="device_sharedpref" path="\."/);
});

test('AI 流正常结束或提前断流都会由当前控制器收尾', async () => {
  const conversation = await readProjectFile('src/context/conversation.tsx');

  assert.match(conversation, /try\s*\{\s*await this\.handleAGUIEventStream/s);
  assert.match(conversation, /finally\s*\{[\s\S]*this\.streamControllers\.get\(sessionId\) === controller/);
  assert.match(conversation, /this\.setAIRunning\(sessionId, false\)/);
});

test('AI 流未收到 RUN_FINISHED 时保留部分内容并标记中断', async () => {
  const messageList = await readProjectFile('src/app/conversation/components/message-list.tsx');
  const { ConversationManager } = await loadConversationManager(async function* () {
    yield { type: 'RUN_STARTED', timestamp: 1 };
    yield { type: 'TEXT_MESSAGE_START' };
    yield { type: 'TEXT_MESSAGE_CONTENT', delta: 'partial answer' };
  });
  const manager = new ConversationManager();
  const originalConsoleError = console.error;

  try {
    console.error = () => {};
    await manager.startAIResponse(
      'session-1',
      7,
      'mobile-node',
      'question',
      (text) => text,
      '响应中断，请重试',
    );

    const state = manager.getSessionState('session-1');
    const response = state?.messages[1];
    assert.equal(state?.isAIRunning, false);
    assert.equal(response?.status, 'interrupted');
    assert.equal(response?.streamError, '响应中断，请重试');
    assert.equal(response?.contentParts?.[0]?.content, 'partial answer');
    assert.equal(manager.getMessageMarkdown('session-1', response?.id), 'partial answer');
    assert.match(messageList, /isAIMessage\s*=[^;]*msg\.status === 'interrupted'/);
    assert.match(messageList, /showActions\s*=\s*isAIMessage/);
  } finally {
    console.error = originalConsoleError;
    delete globalThis.__conversationAiChatStream;
  }
});

test('AI 流收到 RUN_FINISHED 后标记正常结束', async () => {
  const { ConversationManager } = await loadConversationManager(async function* () {
    yield { type: 'RUN_STARTED', timestamp: 1 };
    yield { type: 'TEXT_MESSAGE_START' };
    yield { type: 'TEXT_MESSAGE_CONTENT', delta: 'complete answer' };
    yield { type: 'RUN_FINISHED' };
  });
  const manager = new ConversationManager();

  try {
    await manager.startAIResponse(
      'session-2',
      8,
      'mobile-node',
      'question',
      (text) => text,
      '响应中断，请重试',
    );

    const state = manager.getSessionState('session-2');
    const response = state?.messages[1];
    assert.equal(state?.isAIRunning, false);
    assert.equal(response?.status, 'ended');
    assert.equal(response?.streamError, undefined);
    assert.equal(response?.contentParts?.[0]?.content, 'complete answer');
  } finally {
    delete globalThis.__conversationAiChatStream;
  }
});

test('AI 长流只在文本段结束时渲染完整 Markdown，流式中间态保持纯文本', async () => {
  const messageList = await readProjectFile('src/app/conversation/components/message-list.tsx');
  let releaseStream;
  let markContentReady;
  const contentReady = new Promise((resolve) => {
    markContentReady = resolve;
  });
  const continueStream = new Promise((resolve) => {
    releaseStream = resolve;
  });
  const deltas = [
    '<img src=x onerror=alert(1)>',
    '\n\n| na',
    'me | value |\n| ---',
    ' | --- |\n| item | **ok** |',
    '\n\n```ts\n',
    ...Array(100).fill('const value = 1;\n'),
    '```',
  ];
  const fullText = deltas.join('');
  const dom = new JSDOM('');
  const domPurify = createDOMPurify(dom.window);
  const { sanitizeMarkdownHtml } = await loadSanitizeMarkdownHtml(domPurify);
  const md = new MarkdownIt({ html: true, linkify: true, typographer: true, breaks: true });
  const React = await import('react');
  const { renderToStaticMarkup } = await import('react-dom/server');
  const renderProductionMarkdown = (text) => React.createElement('div', {
    className: 'markdown-body',
    dangerouslySetInnerHTML: { __html: sanitizeMarkdownHtml(md.render(text)) },
  });
  const oldFinalMarkup = renderToStaticMarkup(renderProductionMarkdown(fullText));
  const { ConversationManager } = await loadConversationManager(async function* () {
    yield { type: 'RUN_STARTED', timestamp: 1 };
    yield { type: 'TEXT_MESSAGE_START' };
    for (const delta of deltas) {
      yield { type: 'TEXT_MESSAGE_CONTENT', delta };
    }
    markContentReady();
    await continueStream;
    yield { type: 'TEXT_MESSAGE_END' };
    yield { type: 'RUN_FINISHED' };
  });
  const manager = new ConversationManager();
  const renderedInputs = [];
  let notifications = 0;
  let markStreamingFlush;
  const streamingFlush = new Promise((resolve) => {
    markStreamingFlush = resolve;
  });
  const unsubscribe = manager.subscribe(() => {
    notifications += 1;
    const content = manager.getSessionState('session-long-stream')?.messages[0]?.contentParts?.[0]?.content;
    if (content === fullText) {
      markStreamingFlush();
    }
  });

  try {
    const responsePromise = manager.startAIResponse(
      'session-long-stream',
      9,
      'mobile-node',
      'question',
      (text) => {
        renderedInputs.push(text);
        return renderProductionMarkdown(text);
      },
      '响应中断，请重试',
      false,
    );
    await contentReady;
    await streamingFlush;

    const streamingPart = manager.getSessionState('session-long-stream')?.messages[0]?.contentParts?.[0];
    assert.equal(renderedInputs.length, 0);
    assert.equal(streamingPart?.content, fullText);
    assert.equal(typeof streamingPart?.content, 'string');
    assert.equal(streamingPart?.isStreamingText, true);
    assert.ok(notifications <= 6, `expected batched stream updates, received ${notifications}`);
    assert.match(messageList, /part\.isStreamingText[\s\S]*whitespace-pre-wrap[\s\S]*\{part\.content\}/);
    assert.doesNotMatch(messageList, /dangerouslySetInnerHTML/);
    const streamingHtml = renderToStaticMarkup(React.createElement('span', null, streamingPart.content));
    assert.match(streamingHtml, /&lt;img src=x onerror=alert\(1\)&gt;/);
    assert.doesNotMatch(streamingHtml, /<img/);

    releaseStream();
    await responsePromise;

    const finalPart = manager.getSessionState('session-long-stream')?.messages[0]?.contentParts?.[0];
    assert.deepEqual(renderedInputs, [fullText]);
    const finalMarkup = renderToStaticMarkup(finalPart?.content);
    assert.equal(finalMarkup, oldFinalMarkup);
    assert.match(finalMarkup, /<table>/);
    assert.match(finalMarkup, /<pre><code class="language-ts">/);
    assert.match(finalMarkup, /<img src="x">/);
    assert.doesNotMatch(finalMarkup, /onerror|<script/i);
    assert.equal(finalPart?.isStreamingText, false);
  } finally {
    unsubscribe();
    releaseStream?.();
    dom.window.close();
    delete globalThis.__conversationDOMPurify;
    delete globalThis.__conversationAiChatStream;
  }
});

test('AI 文本段完成后发生流错误不会把最终 Markdown 退回纯文本', async () => {
  const { ConversationManager } = await loadConversationManager(async function* () {
    yield { type: 'TEXT_MESSAGE_START' };
    yield { type: 'TEXT_MESSAGE_CONTENT', delta: '**completed**' };
    yield { type: 'TEXT_MESSAGE_END' };
    throw new Error('stream failed after text end');
  });
  const manager = new ConversationManager();
  const renderedInputs = [];
  const originalConsoleError = console.error;

  try {
    console.error = () => {};
    await manager.startAIResponse(
      'session-ended-before-error',
      9,
      'mobile-node',
      'question',
      (text) => {
        renderedInputs.push(text);
        return `rendered:${text}`;
      },
      '响应中断，请重试',
      false,
    );

    const response = manager.getSessionState('session-ended-before-error')?.messages[0];
    assert.equal(response?.status, 'interrupted');
    assert.deepEqual(renderedInputs, ['**completed**']);
    assert.equal(response?.contentParts?.[0]?.content, 'rendered:**completed**');
    assert.equal(response?.contentParts?.[0]?.isStreamingText, false);
  } finally {
    console.error = originalConsoleError;
    delete globalThis.__conversationAiChatStream;
  }
});

test('AI 文本段开始但首个内容未到达时保持加载状态', { timeout: 5000 }, async () => {
  let markStarted;
  let releaseContent;
  const started = new Promise((resolve) => {
    markStarted = resolve;
  });
  const continueStream = new Promise((resolve) => {
    releaseContent = resolve;
  });
  const { ConversationManager } = await loadConversationManager(async function* () {
    yield { type: 'TEXT_MESSAGE_START' };
    markStarted();
    await continueStream;
    yield { type: 'TEXT_MESSAGE_CONTENT', delta: 'ready' };
    yield { type: 'TEXT_MESSAGE_END' };
    yield { type: 'RUN_FINISHED' };
  });
  const manager = new ConversationManager();

  try {
    const responsePromise = manager.startAIResponse(
      'session-waiting-content',
      9,
      'mobile-node',
      'question',
      (text) => `rendered:${text}`,
      '响应中断，请重试',
      false,
    );
    await started;
    assert.equal(manager.getSessionState('session-waiting-content')?.messages[0]?.status, 'loading');

    releaseContent();
    await responsePromise;
  } finally {
    releaseContent?.();
    delete globalThis.__conversationAiChatStream;
  }
});

test('主动取消 AI 流后保留已接收的部分原文供复制', { timeout: 5000 }, async () => {
  let markContentReady;
  const contentReady = new Promise((resolve) => {
    markContentReady = resolve;
  });
  const { ConversationManager } = await loadConversationManager(async function* (
    _bot,
    _nodeId,
    _message,
    _sessionId,
    options,
  ) {
    yield { type: 'TEXT_MESSAGE_START' };
    yield { type: 'TEXT_MESSAGE_CONTENT', delta: 'partial **copy**' };
    markContentReady();
    await new Promise((resolve) => options.signal.addEventListener('abort', resolve, { once: true }));
  });
  const manager = new ConversationManager();

  try {
    const responsePromise = manager.startAIResponse(
      'session-copy-after-cancel',
      9,
      'mobile-node',
      'question',
      (text) => `rendered:${text}`,
      '响应中断，请重试',
      false,
    );
    await contentReady;
    manager.abortStream('session-copy-after-cancel');
    await responsePromise;

    const response = manager.getSessionState('session-copy-after-cancel')?.messages[0];
    assert.equal(response?.status, 'interrupted');
    assert.equal(response?.streamError, undefined);
    assert.equal(response?.contentParts?.[0]?.content, 'partial **copy**');
    assert.equal(manager.getMessageMarkdown('session-copy-after-cancel', response?.id), 'partial **copy**');
    assert.equal(manager.isSessionRunning('session-copy-after-cancel'), false);
  } finally {
    delete globalThis.__conversationAiChatStream;
  }
});

test('文本、工具和自定义组件按流事件顺序渲染', async () => {
  const { ConversationManager } = await loadConversationManager(async function* () {
    yield { type: 'TEXT_MESSAGE_START' };
    yield { type: 'TEXT_MESSAGE_CONTENT', delta: 'before' };
    yield { type: 'TOOL_CALL_START', toolCallId: 'tool-1', toolCallName: 'inspect' };
    yield { type: 'TOOL_CALL_ARGS', toolCallId: 'tool-1', delta: '{"id":1}' };
    yield { type: 'TOOL_CALL_RESULT', toolCallId: 'tool-1', content: 'done' };
    yield { type: 'CUSTOM', name: 'render_component', value: { component: 'Card', props: { id: 1 } } };
    yield { type: 'TEXT_MESSAGE_START' };
    yield { type: 'TEXT_MESSAGE_CONTENT', delta: 'after' };
    yield { type: 'TEXT_MESSAGE_END' };
    yield { type: 'RUN_FINISHED' };
  });
  const manager = new ConversationManager();

  try {
    await manager.startAIResponse(
      'session-event-order',
      9,
      'mobile-node',
      'question',
      (text) => `rendered:${text}`,
      '响应中断，请重试',
      false,
    );

    const parts = manager.getSessionState('session-event-order')?.messages[0]?.contentParts;
    assert.deepEqual(parts?.map((part) => part.type), ['text', 'tool_call', 'component', 'text']);
    assert.equal(parts?.[0]?.content, 'rendered:before');
    assert.deepEqual(parts?.[1]?.toolCall, {
      id: 'tool-1',
      name: 'inspect',
      args: '{"id":1}',
      result: 'done',
      status: 'completed',
    });
    assert.deepEqual(parts?.[2]?.component, { name: 'Card', props: { id: 1 } });
    assert.equal(parts?.[3]?.content, 'rendered:after');
  } finally {
    delete globalThis.__conversationAiChatStream;
  }
});

test('同会话重连后旧 timer 和回调不会覆盖新回答', { timeout: 5000 }, async () => {
  const originalDateNow = Date.now;
  Date.now = () => 1730000000000;
  let markOldContentReady;
  const oldContentReady = new Promise((resolve) => {
    markOldContentReady = resolve;
  });
  const { ConversationManager } = await loadConversationManager(async function* (
    _bot,
    _nodeId,
    message,
    _sessionId,
    options,
  ) {
    yield { type: 'TEXT_MESSAGE_START' };
    yield { type: 'TEXT_MESSAGE_CONTENT', delta: message };
    if (message === 'old') {
      markOldContentReady();
      await new Promise((resolve) => options.signal.addEventListener('abort', resolve, { once: true }));
      return;
    }
    yield { type: 'TEXT_MESSAGE_END' };
    yield { type: 'RUN_FINISHED' };
  });
  const manager = new ConversationManager();
  let notifications = 0;
  const unsubscribe = manager.subscribe(() => {
    notifications += 1;
  });

  try {
    const oldResponse = manager.startAIResponse(
      'session-reconnect',
      9,
      'mobile-node',
      'old',
      (text) => `rendered:${text}`,
      '响应中断，请重试',
      false,
    );
    await oldContentReady;
    const newResponse = manager.startAIResponse(
      'session-reconnect',
      9,
      'mobile-node',
      'new',
      (text) => `rendered:${text}`,
      '响应中断，请重试',
      false,
    );
    await Promise.all([oldResponse, newResponse]);

    const messages = manager.getSessionState('session-reconnect')?.messages;
    assert.equal(messages?.length, 2);
    assert.notEqual(messages?.[0]?.id, messages?.[1]?.id);
    assert.equal(messages?.[0]?.status, 'interrupted');
    assert.equal(messages?.[0]?.contentParts?.[0]?.content, 'old');
    assert.equal(messages?.[1]?.status, 'ended');
    assert.equal(messages?.[1]?.contentParts?.[0]?.content, 'rendered:new');
    assert.equal(manager.isSessionRunning('session-reconnect'), false);

    const notificationsAfterCompletion = notifications;
    await new Promise((resolve) => setTimeout(resolve, 30));
    assert.equal(notifications, notificationsAfterCompletion);
  } finally {
    Date.now = originalDateNow;
    unsubscribe();
    delete globalThis.__conversationAiChatStream;
  }
});

test('登出后旧流取消收尾不会写入新账号同 ID 会话', { timeout: 5000 }, async () => {
  let markOldContentReady;
  const oldContentReady = new Promise((resolve) => {
    markOldContentReady = resolve;
  });
  const { ConversationManager } = await loadConversationManager(async function* (
    _bot,
    _nodeId,
    _message,
    _sessionId,
    options,
  ) {
    yield { type: 'TEXT_MESSAGE_START' };
    yield { type: 'TEXT_MESSAGE_CONTENT', delta: 'old-account-secret' };
    markOldContentReady();
    await new Promise((resolve) => options.signal.addEventListener('abort', resolve, { once: true }));
  });
  const manager = new ConversationManager();

  try {
    const oldResponse = manager.startAIResponse(
      'shared-session-id',
      9,
      'mobile-node',
      'old',
      (text) => `rendered:${text}`,
      '响应中断，请重试',
      false,
    );
    await oldContentReady;

    manager.clearAll();
    manager.initSession('shared-session-id');
    await oldResponse;

    const newScopeState = manager.getSessionState('shared-session-id');
    assert.deepEqual(newScopeState?.messages, []);
    assert.equal(newScopeState?.messageMarkdown.size, 0);
    assert.equal(manager.isSessionRunning('shared-session-id'), false);
  } finally {
    manager.clearAll();
    delete globalThis.__conversationAiChatStream;
  }
});

test('发送中的会话可渲染本地消息并由全局清理终止活跃流', { timeout: 5000 }, async () => {
  let activeSignal;
  let markStreamStarted;
  const streamStarted = new Promise((resolve) => {
    markStreamStarted = resolve;
  });
  const { ConversationManager } = await loadConversationManager(async function* (
    _bot,
    _nodeId,
    _message,
    _sessionId,
    options,
  ) {
    activeSignal = options.signal;
    markStreamStarted();
    await new Promise((resolve) => {
      activeSignal.addEventListener('abort', resolve, { once: true });
    });
  });
  const manager = new ConversationManager();

  try {
    const response = manager.startAIResponse(
      'session-cancel',
      9,
      'mobile-node',
      'cancel me',
      (text) => `rendered:${text}`,
      '响应中断，请重试',
    );
    await streamStarted;

    const runningState = manager.getSessionState('session-cancel');
    assert.equal(runningState?.isAIRunning, true);
    assert.equal(runningState?.messages[0]?.message, 'rendered:cancel me');
    assert.equal(runningState?.messages[1]?.status, 'loading');

    manager.clearAll();
    await response;

    assert.equal(activeSignal.aborted, true);
    assert.equal(manager.getSessionState('session-cancel'), undefined);
    assert.deepEqual(manager.getRunningSessionIds(), []);
    assert.deepEqual(manager.getCacheStats(), { total: 0, running: 0, maxSize: 10 });
  } finally {
    delete globalThis.__conversationAiChatStream;
  }
});

test('对话抽屉使用明确返回入口并限制在动态视口内', async () => {
  const sidebar = await readProjectFile('src/app/conversation/components/conversation-sidebar.tsx');
  const shellStyles = await readProjectFile('src/app/conversation/components/conversation-drawer-shell.module.css');

  assert.match(sidebar, /LeftOutline/);
  assert.match(sidebar, /t\('chat\.backToAppList'\)/);
  assert.doesNotMatch(sidebar, /CloseOutline/);
  assert.match(sidebar, /truncate text-base font-medium[^\n]*backToAppList/);
  assert.match(sidebar, /text-\[17px\] leading-6/);
  assert.match(sidebar, /min-h-0 flex-1 overflow-y-auto/);
  assert.match(sidebar, /placeholder=\{t\('common\.search'\)\}/);
  assert.match(sidebar, /flex h-full max-h-full w-full/);
  assert.match(sidebar, /h-full max-h-full/);
  assert.doesNotMatch(sidebar, /h-\[100dvh\]/);
  assert.match(sidebar, /overflow-hidden/);
  assert.doesNotMatch(sidebar, /t\('chat\.conversationHistory'\)/);
  assert.match(shellStyles, /position:\s*absolute/);
  assert.match(shellStyles, /inset-block:\s*0/);
});

test('会话侧栏在距离或速度达标时打开，快速左划时关闭', async () => {
  const source = await readProjectFile('src/app/conversation/utils/drawerGesture.ts');
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ES2022, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const gesture = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`);

  assert.equal(gesture.shouldOpenConversationDrawer({ offset: 120, drawerWidth: 300, velocityX: 0 }), true);
  assert.equal(gesture.shouldOpenConversationDrawer({ offset: 80, drawerWidth: 300, velocityX: 0 }), false);
  assert.equal(gesture.shouldOpenConversationDrawer({ offset: 40, drawerWidth: 300, velocityX: 0.5 }), true);
  assert.equal(gesture.shouldOpenConversationDrawer({ offset: 260, drawerWidth: 300, velocityX: -0.5 }), false);
});

test('可安全重试的移动列表复用下拉刷新并保留旧内容', async () => {
  const pullToRefresh = await readProjectFile('src/components/mobile-pull-to-refresh/index.tsx');
  const pullToRefreshStyles = await readProjectFile('src/components/mobile-pull-to-refresh/index.module.css');
  const workbench = await readProjectFile('src/app/workbench/page.tsx');
  const conversations = await readProjectFile('src/app/conversations/page.tsx');
  const sidebar = await readProjectFile('src/app/conversation/components/conversation-sidebar.tsx');

  assert.match(pullToRefresh, /import \{ PullToRefresh, Toast \} from 'antd-mobile'/);
  assert.match(pullToRefresh, /status === 'complete' && refreshFailed/);
  assert.match(pullToRefresh, /Toast\.show\(\{ content: t\('refresh\.failed'\)/);
  assert.match(pullToRefresh, /className=\{styles\.root\}/);
  assert.match(pullToRefreshStyles, /min-height:\s*100%/);
  assert.match(pullToRefreshStyles, /\.adm-pull-to-refresh-content/);
  assert.match(pullToRefreshStyles, /flex:\s*1 0 auto/);
  assert.match(workbench, /MobilePullToRefresh[\s\S]*preserveContent: true/);
  assert.match(conversations, /MobilePullToRefresh[\s\S]*preserveContent: true/);
  assert.match(sidebar, /MobilePullToRefresh[\s\S]*preserveContent: true/);
  assert.match(workbench, /if \(!preserveContent\) \{\s*setLoading\(true\)/);
  assert.match(conversations, /if \(!preserveContent\) \{\s*setLoading\(true\)/);
});

test('会话组件文件统一使用小写 kebab-case', async () => {
  const componentsRoot = new URL('src/app/conversation/components/', projectRoot);
  const componentFiles = await readdir(componentsRoot);
  const customComponentFiles = await readdir(new URL('custom-components/', componentsRoot));
  const tsxFiles = [...componentFiles, ...customComponentFiles].filter((file) => file.endsWith('.tsx'));

  for (const file of tsxFiles) {
    assert.match(file, /^[a-z0-9]+(?:-[a-z0-9]+)*\.tsx$/);
  }
});
