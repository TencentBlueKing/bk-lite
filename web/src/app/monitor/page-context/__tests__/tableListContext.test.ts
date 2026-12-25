import { afterEach, expect, it } from 'vitest';
import { buildTableListContext } from '../tableListContext';

afterEach(() => {
  document.body.innerHTML = '';
});

it('is included in buildTableListContext alongside the table', () => {
  document.body.innerHTML = `
    <div class="ant-tree">
      <div class="ant-tree-treenode ant-tree-treenode-selected">
        <span class="ant-tree-node-content-wrapper ant-tree-node-selected">
          <span class="ant-tree-title">操作系统（2）</span>
        </span>
      </div>
      <div class="ant-tree-treenode">
        <span class="ant-tree-node-content-wrapper">
          <span class="ant-tree-title">数据库（22）</span>
        </span>
      </div>
    </div>
    <div class="ant-table">
      <table>
        <thead><tr><th>对象名称</th></tr></thead>
        <tbody class="ant-table-tbody">
          <tr class="ant-table-row"><td>主机</td></tr>
        </tbody>
      </table>
    </div>
  `;
  const sections = buildTableListContext({ heading: '正在查看监控对象' }).sections || [];
  const tree = sections.find((section) => section.id === 'page-tree');
  expect(tree?.content).toContain('数据库（22）');
  expect(tree?.content).toContain('操作系统（2） [当前]');
  expect(sections.map((section) => section.content).join('\n')).toContain('主机');
});
