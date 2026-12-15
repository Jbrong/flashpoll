import { NavLink } from 'react-router-dom';

/** "Poll | Retro board" on the create pages. Plain links, so each kind has its own URL. */
export default function KindSwitch() {
  return (
    <nav className="kind-switch" aria-label="What to create">
      <NavLink to="/" end>
        Poll
      </NavLink>
      <NavLink to="/b/new">Retro board</NavLink>
    </nav>
  );
}
