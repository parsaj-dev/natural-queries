import { IconMoon, IconSun } from '@tabler/icons-react';
import { NavLink } from 'react-router-dom';
import { useComputedColorScheme, useMantineColorScheme } from '@mantine/core';
import type { ApiStatus } from '@/hooks/useApiStatus';
import classes from './Layout.module.css';

const links = [
  { to: '/', label: 'Ask', end: true },
  { to: '/tables', label: 'Tables', end: false },
  { to: '/map', label: 'Map', end: false },
  { to: '/learn', label: 'Learn', end: false },
  { to: '/about', label: 'How it works', end: false },
];

const STATUS_TEXT: Record<ApiStatus, string> = {
  checking: 'Checking the API',
  waking: 'API is waking up',
  ready: 'API ready',
  down: 'API unreachable',
};

export function Header({ apiStatus }: { apiStatus: ApiStatus }) {
  const { setColorScheme } = useMantineColorScheme();
  const scheme = useComputedColorScheme('light');

  return (
    <header className={classes.header}>
      <NavLink to="/" className={classes.brand}>
        {/* Four strata of a well log. */}
        <svg viewBox="0 0 16 20" width="16" height="20" aria-hidden="true">
          <rect x="0" y="0" width="16" height="3" fill="currentColor" />
          <rect x="0" y="5" width="16" height="6" fill="var(--nq-sand)" />
          <rect x="0" y="13" width="16" height="2" fill="currentColor" />
          <rect x="0" y="17" width="16" height="3" fill="var(--nq-blue)" />
        </svg>
        Natural Queries
      </NavLink>

      <nav className={classes.nav} aria-label="Main">
        {links.map((link) => (
          <NavLink
            key={link.to}
            to={link.to}
            end={link.end}
            className={({ isActive }) => (isActive ? `${classes.link} ${classes.active}` : classes.link)}
          >
            {link.label}
          </NavLink>
        ))}
      </nav>

      <div className={classes.tools}>
        <span className={classes.status} data-status={apiStatus} role="status">
          <span className={classes.dot} aria-hidden="true" />
          <span className={classes.statusText}>{STATUS_TEXT[apiStatus]}</span>
        </span>
        <button
          type="button"
          className={classes.themeButton}
          onClick={() => setColorScheme(scheme === 'dark' ? 'light' : 'dark')}
          aria-label={scheme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
        >
          {scheme === 'dark' ? <IconSun size={18} /> : <IconMoon size={18} />}
        </button>
      </div>
    </header>
  );
}
