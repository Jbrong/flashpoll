import { type FormEvent, useId, useState } from 'react';
import { toError } from '../lib/api';
import type { BoardCard, BoardComment } from '../lib/types';
import ErrorMessage from './ErrorMessage';
import PostForm, { MAX_TEXT } from './PostForm';

const plural = (n: number, noun: string) => `${n} ${noun}${n === 1 ? '' : 's'}`;

interface ParticipantActions {
  /** Board accepts changes (open, not locked or closed). */
  open: boolean;
  allowAnonymous: boolean;
  name: string;
  onNameNeeded: () => void;
  mine: boolean;
  voted: boolean;
  votesLeft: number;
  onVote: (vote: boolean) => Promise<void>;
  onEdit: (text: string) => Promise<void>;
  onDelete: () => Promise<void>;
  onComment: (text: string, anonymous: boolean) => Promise<void>;
}

interface AdminActions {
  onModerateCard: () => Promise<void>;
  onModerateComment: (comment: BoardComment) => Promise<void>;
}

type BoardCardItemProps = { card: BoardCard } & (
  | ({ mode: 'participant' } & ParticipantActions)
  | ({ mode: 'admin' } & AdminActions)
);

/** One card: text, author, votes, comments, and what this viewer may do with it. */
export default function BoardCardItem(props: BoardCardItemProps) {
  const { card } = props;
  const id = useId();
  const [editing, setEditing] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [showComments, setShowComments] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(toError(err));
    } finally {
      setBusy(false);
    }
  }

  const participant = props.mode === 'participant' ? props : null;
  const admin = props.mode === 'admin' ? props : null;
  const canChange = Boolean(participant?.open && participant.mine);
  const commentsLabel = `Comments (${card.comments.length})`;

  return (
    <article
      className={`board-card${participant?.mine ? ' mine' : ''}`}
      aria-labelledby={editing ? undefined : `${id}-text`}
    >
      {editing && participant ? (
        <EditForm
          initial={card.text}
          onCancel={() => setEditing(false)}
          onSave={async (text) => {
            await participant.onEdit(text);
            setEditing(false);
          }}
        />
      ) : (
        <p id={`${id}-text`} className="card-text">
          {card.text}
        </p>
      )}

      {/* Anonymous posts have no byline: only real names are shown. */}
      {(card.author || participant?.mine || card.edited) && (
        <p className="card-byline">
          {card.author && <span>{card.author}</span>}
          {participant?.mine && <span className="tag">You</span>}
          {card.edited && (
            <span className="muted">{card.author || participant?.mine ? ' · edited' : 'Edited'}</span>
          )}
        </p>
      )}

      <div className="card-actions">
        {participant ? (
          <button
            type="button"
            className={`vote-button${participant.voted ? ' voted' : ''}`}
            aria-pressed={participant.voted}
            disabled={
              busy || !participant.open || (!participant.voted && participant.votesLeft <= 0)
            }
            title={
              !participant.voted && participant.votesLeft <= 0 && participant.open
                ? 'No votes left. Remove a vote to use it here.'
                : undefined
            }
            onClick={() => run(() => participant.onVote(!participant.voted))}
          >
            <span aria-hidden="true">▲</span> {participant.voted ? 'Voted' : 'Vote'}
          </button>
        ) : null}
        <span className="vote-count">
          {card.votes === null ? 'Votes hidden' : plural(card.votes, 'vote')}
        </span>

        <button
          type="button"
          className="link-button"
          aria-expanded={showComments}
          aria-controls={`${id}-comments`}
          onClick={() => setShowComments((s) => !s)}
        >
          {commentsLabel}
        </button>

        {canChange && !editing && !confirmingDelete && (
          <>
            <button type="button" className="link-button" onClick={() => setEditing(true)}>
              Edit
            </button>
            <button type="button" className="link-button danger-link" onClick={() => setConfirmingDelete(true)}>
              Delete
            </button>
          </>
        )}
        {admin && !confirmingDelete && (
          <button type="button" className="link-button danger-link" onClick={() => setConfirmingDelete(true)}>
            Delete card
          </button>
        )}
      </div>

      {confirmingDelete && (
        <div className="confirm-row" role="group" aria-label="Confirm delete">
          <span>Delete this card and its comments?</span>
          <button
            type="button"
            className="button danger small"
            disabled={busy}
            onClick={() =>
              run(async () => {
                await (admin ? admin.onModerateCard() : participant!.onDelete());
                setConfirmingDelete(false);
              })
            }
          >
            Yes, delete
          </button>
          <button type="button" className="button secondary small" onClick={() => setConfirmingDelete(false)}>
            Cancel
          </button>
        </div>
      )}

      <ErrorMessage error={error} />

      {showComments && (
        <div id={`${id}-comments`} className="comments">
          {card.comments.length === 0 && <p className="muted">No comments yet.</p>}
          <ul>
            {card.comments.map((comment) => (
              <li key={comment.comment_id}>
                <p className="comment-text">{comment.text}</p>
                {(comment.author || admin) && (
                  <p className="card-byline">
                    {comment.author && <span>{comment.author}</span>}
                    {admin && (
                      <button
                        type="button"
                        className="link-button danger-link"
                        aria-label={`Delete comment: ${comment.text.slice(0, 40)}`}
                        onClick={() => run(() => admin.onModerateComment(comment))}
                        disabled={busy}
                      >
                        Delete
                      </button>
                    )}
                  </p>
                )}
              </li>
            ))}
          </ul>
          {participant?.open && (
            <PostForm
              compact
              label="Add a comment"
              placeholder="Add a comment"
              submitLabel="Comment"
              allowAnonymous={participant.allowAnonymous}
              name={participant.name}
              onNameNeeded={participant.onNameNeeded}
              onSubmit={participant.onComment}
            />
          )}
        </div>
      )}
    </article>
  );
}

function EditForm({
  initial,
  onSave,
  onCancel,
}: {
  initial: string;
  onSave: (text: string) => Promise<void>;
  onCancel: () => void;
}) {
  const id = useId();
  const [text, setText] = useState(initial);
  const [error, setError] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!text.trim()) return setError(new Error('A card needs some text. Delete it instead?'));
    setBusy(true);
    try {
      await onSave(text.trim());
    } catch (err) {
      setError(toError(err));
      setBusy(false);
    }
  }

  return (
    <form className="post-form compact" onSubmit={submit} noValidate>
      <label htmlFor={id} className="sr-only">
        Edit card
      </label>
      <textarea id={id} value={text} onChange={(e) => setText(e.target.value)} maxLength={MAX_TEXT} rows={3} />
      <ErrorMessage error={error} />
      <div className="actions tight">
        <button type="submit" className="button small" disabled={busy}>
          Save
        </button>
        <button type="button" className="button secondary small" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
