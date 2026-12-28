import React from 'react';
import { render, cleanup } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { DashboardPanel } from '../index';

afterEach(cleanup);

const styles = {
  panel: 'panel',
  panelHeader: 'header',
  panelHeading: 'heading',
  panelTitle: 'title',
  panelSubTitle: 'subtitle',
};

describe('dashboard panel', () => {
  it('keeps the title, subtitle, class, and body structure', () => {
    const props = {
      title: 'CPU',
      subtitle: 'Last hour',
      className: 'selected',
      bodyClassName: 'body',
      styles,
      children: <span>42%</span>,
    };
    const { container } = render(<DashboardPanel {...props} />);
    expect(container.querySelector('.panel.selected > .header > .heading > h3.title')?.textContent).toBe('CPU');
    expect(container.querySelector('.heading > .subtitle')?.textContent).toBe('Last hour');
    expect(container.querySelector('.panel.selected > .body > span')?.textContent).toBe('42%');
  });
});
