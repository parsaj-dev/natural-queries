import { Outlet } from 'react-router-dom';
import { DATA_DATE } from '@/data/freshness';
import { useApiStatus } from '@/hooks/useApiStatus';
import { Header } from './Header';
import classes from './Layout.module.css';

export function AppShellLayout() {
  // Pinging here wakes the sleeping API as soon as any page opens.
  const apiStatus = useApiStatus();

  return (
    <div className={classes.shell}>
      <Header apiStatus={apiStatus} />
      <main className={classes.main}>
        <Outlet context={apiStatus} />
      </main>
      <footer className={classes.footer}>
        <span>
          Data: Alberta Water Well Information Database, published by the Government of Alberta
          {DATA_DATE ? `, as of ${DATA_DATE}` : ''}.
        </span>
        <a href="https://github.com/parsaj-dev/natural-queries">Source on GitHub</a>
      </footer>
    </div>
  );
}
