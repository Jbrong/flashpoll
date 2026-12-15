import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import CopyField from './CopyField';

interface CreatedLinksProps {
  title: string;
  subtitle: ReactNode;
  shareUrl: string;
  shareHint: string;
  adminUrl: string;
  adminHint: string;
  /** Shown above the links when losing the admin link would hurt (boards). */
  adminWarning?: string;
  openPath: string;
  openLabel: string;
  resetLabel: string;
  onReset: () => void;
}

/** The "it's live" screen after creating a poll or board: share link, admin link shown once. */
export default function CreatedLinks(props: CreatedLinksProps) {
  return (
    <div className="created">
      <h1>{props.title}</h1>
      <p className="muted">{props.subtitle}</p>
      {props.adminWarning && (
        <p className="save-callout" role="note">
          {props.adminWarning}
        </p>
      )}
      <CopyField label="Share link" value={props.shareUrl} hint={props.shareHint} />
      <CopyField label="Admin link" value={props.adminUrl} hint={props.adminHint} />
      <div className="actions">
        <Link to={props.openPath} className="button">
          {props.openLabel}
        </Link>
        <button type="button" className="button secondary" onClick={props.onReset}>
          {props.resetLabel}
        </button>
      </div>
    </div>
  );
}
