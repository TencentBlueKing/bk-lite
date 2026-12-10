import { describe, expect, it } from 'vitest';
import en from '../../locales/en.json';
import zh from '../../locales/zh.json';
import {
  COLLECTOR_ACTION_LABEL_KEY,
  CONFIRM_OPERATION_TYPES,
  HOSTED_COMPONENT_MENU,
  buildHostedCollectorCards,
  collectorOperationRequest,
  hostedCollectorRosterKey
} from '../collectorConfig';

const zhNode = zh['node-manager'].cloudregion.node;
const enNode = en['node-manager'].cloudregion.node;

describe('hosted component menu', () => {
  it('puts process actions above collector actions in both languages', () => {
    expect(HOSTED_COMPONENT_MENU.map((group) => group.labelKey)).toEqual([
      'processGroup',
      'collectorGroup'
    ]);
    expect(HOSTED_COMPONENT_MENU[0].items).toEqual([
      'startProcess',
      'pauseProcess',
      'restartProcess'
    ]);
    expect(HOSTED_COMPONENT_MENU[1].items).toEqual([
      'installCollector',
      'startComponent',
      'stopComponent',
      'uninstallCollector'
    ]);
    expect(HOSTED_COMPONENT_MENU.flatMap((group) => [...group.items])).not.toContain(
      'uninstallController'
    );

    expect(zhNode.processGroup).toBe('进程');
    expect(zhNode.collectorGroup).toBe('采集器');
    expect(zhNode.startProcess).toBe('启动进程');
    expect(zhNode.pauseProcess).toBe('暂停进程');
    expect(zhNode.restartProcess).toBe('重启进程');
    expect(zhNode.installCollector).toBe('安装/更新组件');
    expect(zhNode.startComponent).toBe('启动组件');
    expect(zhNode.stopComponent).toBe('停止组件');
    expect(zhNode.uninstallCollector).toBe('卸载组件');

    expect(enNode.processGroup).toBe('Process');
    expect(enNode.collectorGroup).toBe('Collector');
    expect(enNode.startProcess).toBe('Start Process');
    expect(enNode.pauseProcess).toBe('Pause Process');
    expect(enNode.restartProcess).toBe('Restart Process');
    expect(enNode.startComponent).toBe('Start Component');
    expect(enNode.stopComponent).toBe('Stop Component');
  });

  it('confirms pause, restart, stop component, and uninstall only', () => {
    expect(CONFIRM_OPERATION_TYPES).toEqual([
      'pauseProcess',
      'restartProcess',
      'stopComponent',
      'uninstallCollector'
    ]);
    expect(zhNode.pauseProcessInfo).toBe('您确定要暂停这些进程吗？');
    expect(zhNode.restartProcessInfo).toBe('您确定要重启这些进程吗？');
    expect(zhNode.stopComponentInfo).toBe('您确定要停止这些组件吗？');
    expect(enNode.pauseProcessInfo).toBe(
      'Are you sure you want to pause these processes?'
    );
    expect(enNode.stopComponentInfo).toBe(
      'Are you sure you want to stop these components?'
    );
  });

  it('keeps historical stop as pause process and gives component actions their own labels', () => {
    expect(COLLECTOR_ACTION_LABEL_KEY.stop).toBe('pauseProcess');
    expect(COLLECTOR_ACTION_LABEL_KEY.stop_component).toBe('stopComponent');
    expect(COLLECTOR_ACTION_LABEL_KEY.start_component).toBe('startComponent');
    expect(zhNode[COLLECTOR_ACTION_LABEL_KEY.stop]).toBe('暂停进程');
    expect(zhNode[COLLECTOR_ACTION_LABEL_KEY.stop_component]).toBe('停止组件');
    expect(enNode[COLLECTOR_ACTION_LABEL_KEY.stop]).toBe('Pause Process');
    expect(enNode[COLLECTOR_ACTION_LABEL_KEY.start_component]).toBe(
      'Start Component'
    );
    expect(collectorOperationRequest('pauseProcess')).toBe('stop');
    expect(collectorOperationRequest('stopComponent')).toBe('stop_component');
    expect(collectorOperationRequest('startProcess')).toBe('start');
    expect(collectorOperationRequest('startComponent')).toBe('start_component');
  });
});

describe('hosted collector cards', () => {
  it('uses the roster and the version written on the node', () => {
    const cards = buildHostedCollectorCards({
      status: {
        collectors: [
          { collector_id: 'telegraf', status: 0, dispatch_stopped: true }
        ],
        collectors_install: [{ collector_id: 'vector', status: 11 }]
      },
      versions: [
        {
          component_type: 'collector',
          component_id: 'telegraf',
          version: '3.1.4',
          latest_version: '3.2.0',
          upgradeable: true
        }
      ]
    });

    expect(cards.map((item) => item.collector_id)).toEqual([
      'telegraf',
      'vector'
    ]);
    expect(cards[0].dispatch_stopped).toBe(true);
    expect(cards[0].pack_version).toBe('3.1.4');
    expect(cards[1].pack_version).toBe('');
  });

  it('changes the roster key when a card or its version disappears', () => {
    const before = buildHostedCollectorCards({
      status: {
        collectors: [{ collector_id: 'telegraf', status: 0, dispatch_stopped: true }]
      },
      versions: [
        { component_type: 'collector', component_id: 'telegraf', version: '1.0.0' }
      ]
    });
    const after = buildHostedCollectorCards({
      status: { collectors: [] },
      versions: []
    });

    expect(hostedCollectorRosterKey(before)).not.toBe(hostedCollectorRosterKey(after));
    expect(after).toEqual([]);
  });
});
