import { type FormEvent, useId, useState } from 'react';
import { toError } from '../lib/api';
import { MAX_NAME_LENGTH } from '../lib/displayName';
import ErrorMessage from './ErrorMessage';

export const MAX_TEXT = 280;

interface PostFormProps {
  label: string;
  placeholder: string;
  submitLabel: string;
  allowAnonymous: boolean;
  name: string;
  onNameChange: (name: string) => void;
  onSubmit: (text: string, anonymous: boolean) => Promise<void>;
  onCancel?: () => void;
  compact?: boolean;
}

/** Text box for a new card or comment, with the anonymous option (docs/spec.md, 6.2). */
export default function PostForm(props: PostFormProps) {
  const { allowAnonymous, name } = props;
  const id = useId();
  const [text, setText] = useState('');
  // Until they tick or untick the box, post anonymously only if they haven't given a name.
  const [anonymousChoice, setAnonymousChoice] = useState<boolean | null>(null);
  const anonymous = anonymousChoice ?? !name.trim();
  // Once shown, the name field stays while they type into it.
  const [askedForName, setAskedForName] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const postAnonymously = allowAnonymous && anonymous;
  const needsName = !postAnonymously && !name.trim();
  const showNameField = askedForName || (needsName && (anonymousChoice === false || !allowAnonymous));

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!text.trim()) return setError(new Error('Write something first.'));
    if (needsName) {
      setAskedForName(true);
      return setError(
        new Error(allowAnonymous ? 'Add your name, or post anonymously.' : 'Add your name to post.'),
      );
    }
    setBusy(true);
    setError(null);
    try {
      await props.onSubmit(text.trim(), postAnonymously);
      setText('');
    } catch (err) {
      setError(toError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className={`post-form${props.compact ? ' compact' : ''}`} onSubmit={submit} noValidate>
      <label htmlFor={`${id}-text`} className={props.compact ? 'sr-only' : undefined}>
        {props.label}
      </label>
      <textarea
        id={`${id}-text`}
        value={text}
        onChange={(e) => setText(e.target.value)}
        maxLength={MAX_TEXT}
        rows={props.compact ? 2 : 3}
        placeholder={props.placeholder}
        aria-describedby={`${id}-count`}
      />
      <div className="post-meta">
        {allowAnonymous ? (
          <label className="checkbox inline">
            <input
              type="checkbox"
              checked={anonymous}
              onChange={(e) => {
                setAnonymousChoice(e.target.checked);
                if (!e.target.checked && !name.trim()) setAskedForName(true);
              }}
            />
            Post anonymously
          </label>
        ) : (
          <span />
        )}
        <span id={`${id}-count`} className="hint char-count">
          {text.length}/{MAX_TEXT}
        </span>
      </div>
      {showNameField && (
        <div className="inline-name">
          <label htmlFor={`${id}-name`}>Your name</label>
          <input
            id={`${id}-name`}
            value={name}
            onChange={(e) => props.onNameChange(e.target.value)}
            maxLength={MAX_NAME_LENGTH}
            autoComplete="nickname"
          />
        </div>
      )}
      <ErrorMessage error={error} />
      <div className="actions tight">
        <button type="submit" className="button primary" disabled={busy}>
          {busy ? 'Posting…' : props.submitLabel}
        </button>
        {props.onCancel && (
          <button type="button" className="button secondary" onClick={props.onCancel}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
