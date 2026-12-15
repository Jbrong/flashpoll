import { type FormEvent, useState } from 'react';
import { MAX_NAME_LENGTH } from '../lib/displayName';

interface NameControlProps {
  name: string;
  onSave: (name: string) => void;
  /** Open as a prompt (first visit, no name yet). */
  prompt: boolean;
  onDismissPrompt: () => void;
  /** The board doesn't allow anonymous posts. */
  required: boolean;
  /** Id for the name input, so the page can focus it. */
  inputId: string;
}

/** "Posting as Sam · Change". The name stays in this browser (docs/spec.md, 6.2). */
export default function NameControl({
  name,
  onSave,
  prompt,
  onDismissPrompt,
  required,
  inputId: id,
}: NameControlProps) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(name);
  const open = editing || prompt;

  function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    onSave(draft.trim());
    setEditing(false);
    onDismissPrompt();
  }

  if (!open) {
    return (
      <p className="name-control">
        {name ? (
          <>
            Posting as <strong>{name}</strong>
          </>
        ) : (
          'No display name set'
        )}{' '}
        <button
          type="button"
          className="link-button"
          onClick={() => {
            setDraft(name);
            setEditing(true);
          }}
        >
          {name ? 'Change' : 'Add name'}
        </button>
      </p>
    );
  }

  return (
    <form className="name-form" onSubmit={save}>
      <label htmlFor={id}>
        Your display name {!required && <span className="optional">(optional)</span>}
      </label>
      <p className="hint">Shown on your cards and comments. Saved only in this browser.</p>
      <div className="name-row">
        <input
          id={id}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          maxLength={MAX_NAME_LENGTH}
          autoComplete="nickname"
          placeholder="e.g. Alex"
        />
        <button type="submit" className="button">
          Save
        </button>
        <button
          type="button"
          className="button secondary"
          onClick={() => {
            setEditing(false);
            onDismissPrompt();
          }}
        >
          {prompt && !editing ? 'Skip' : 'Cancel'}
        </button>
      </div>
    </form>
  );
}
