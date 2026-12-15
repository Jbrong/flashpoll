import { Link, Outlet, useLocation } from 'react-router-dom';

export default function Layout() {
  // Boards have several columns side by side on wide screens; give them the room.
  const { pathname } = useLocation();
  const wide = pathname.startsWith('/b/') && pathname !== '/b/new';
  return (
    <div className={`shell${wide ? ' wide' : ''}`}>
      <header className="site-header">
        <Link to="/" className="brand" aria-label="Flashpoll home">
          <img src="/logo.png" alt="Flashpoll" width="160" height="36" />
        </Link>
      </header>
      <main className="card">
        <Outlet />
      </main>
      <footer className="site-footer">
        No accounts. Polls and boards delete themselves after they close.
      </footer>
    </div>
  );
}
