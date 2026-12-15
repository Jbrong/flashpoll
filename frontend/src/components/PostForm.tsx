import { type FormEvent, useId, useState } from 'react';
import { toError } from '../lib/api';
import ErrorMessage from './ErrorMessage';

export const MAX_TEXT = 280;

interface PostFormProps {
  label: string;
  placeholder: string;
  submitLabel: string;
  allowAnonymous: boolean;
  name: string;
  /** Called when they try to post without a name on a board that needs one. */
  onNameNeeded: () => void;
  onSubmit: (text: string, anonymous: boolean) => Promise<void>;
  onCancel?: () => void;
  compact?: boolean;
}

/**
 * Text box for a new card or comment (docs/spec.md, 6.2). Posts under their display name if they
 * have one; otherwise anonymously, or, on boards that don't allow that, sends them to the name
 * control at the top. That is the only place to set a name.
 */
export default function PostForm(props: PostFormProps) {
  const { allowAnonymous, name } = props;
  const id = useId();
  const [text, setText] = useState('');
  const [error, setError] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const postAnonymously = allowAnonymous && !name.trim();
  const needsName = !allowAnonymous && !name.trim();

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!text.trim()) return setError(new Error('Write something first.'));
    if (needsName) {
      props.onNameNeeded();
      return setError(new Error('Add your name at the top to post.'));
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
        <span />
        <span id={`${id}-count`} className="hint char-count">
          {text.length}/{MAX_TEXT}
        </span>
      </div>
      <ErrorMessage error={error} />
      <div className="actions tight">
        <button type="submit" className="button" disabled={busy}>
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
