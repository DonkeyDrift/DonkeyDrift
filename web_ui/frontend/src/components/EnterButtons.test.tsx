import '@testing-library/jest-dom/vitest';
import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { DonkeyEntryLink, DrifterConsoleEntryLink } from './EnterButtons';

vi.mock('@/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

describe('entry link components (Issue #175 nav-link style)', () => {
  it('renders each entry with the de-emphasized advanced link style', () => {
    render(
      <MemoryRouter>
        <DonkeyEntryLink />
        <DrifterConsoleEntryLink />
      </MemoryRouter>,
    );
    const donkeyLink = screen.getByText('common.enterButtons.donkey').closest('a');
    const consoleLink = screen.getByText('common.enterButtons.drifterConsole').closest('a');
    expect(donkeyLink).toBeInTheDocument();
    expect(consoleLink).toBeInTheDocument();
    // 弱化处理：更小字号 + 更淡颜色，一眼可辨为高级选项
    expect(donkeyLink?.className).toContain('text-xs');
    expect(donkeyLink?.className).toContain('text-zinc-500');
    expect(consoleLink?.className).toContain('text-xs');
    expect(consoleLink?.className).toContain('text-zinc-500');
  });
});

describe('DonkeyEntryLink', () => {
  it('links to the embedded Donkey menu route in the current tab', () => {
    render(
      <MemoryRouter>
        <DonkeyEntryLink />
      </MemoryRouter>,
    );
    const link = screen.getByText('common.enterButtons.donkey').closest('a');
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute('href', '/donkey');
    expect(link).not.toHaveAttribute('target');
  });

  it('highlights cyan when the current route is /donkey', () => {
    render(
      <MemoryRouter initialEntries={['/donkey']}>
        <DonkeyEntryLink />
      </MemoryRouter>,
    );
    const link = screen.getByText('common.enterButtons.donkey').closest('a');
    expect(link?.className).toContain('text-cyan-500');
  });
});

describe('DrifterConsoleEntryLink', () => {
  it('links to the embedded Drifter Console route in the current tab', () => {
    render(
      <MemoryRouter>
        <DrifterConsoleEntryLink />
      </MemoryRouter>,
    );
    const link = screen.getByText('common.enterButtons.drifterConsole').closest('a');
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute('href', '/console');
  });
});
