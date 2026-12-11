import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';

// Runs the script index.html ships, so the rule is tested where it lives.
const html = readFileSync(resolve(__dirname, '../../index.html'), 'utf8');
const script = /<script id="start-scheme">([\s\S]*?)<\/script>/.exec(html)![1];

function open(saved: string | null, system: 'dark' | 'light' | 'none') {
  localStorage.clear();
  if (saved) {
    localStorage.setItem('mantine-color-scheme-value', saved);
  }
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes(system) }));
  document.documentElement.removeAttribute('data-mantine-color-scheme');
  new Function(script)();
  return document.documentElement.getAttribute('data-mantine-color-scheme');
}

describe('the scheme the site opens in', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('is light when the visitor has no preference', () => {
    expect(open(null, 'none')).toBe('light');
  });

  it('follows the system when it states one', () => {
    expect(open(null, 'dark')).toBe('dark');
    expect(open(null, 'light')).toBe('light');
  });

  it('puts a saved choice above the system', () => {
    expect(open('light', 'dark')).toBe('light');
    expect(open('dark', 'light')).toBe('dark');
    expect(open('dark', 'none')).toBe('dark');
  });

  it('treats a saved "auto" as no choice', () => {
    expect(open('auto', 'none')).toBe('light');
    expect(open('auto', 'dark')).toBe('dark');
  });

  it('is light when storage cannot be read', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    expect(open(null, 'dark')).toBe('light');
    vi.restoreAllMocks();
  });
});
