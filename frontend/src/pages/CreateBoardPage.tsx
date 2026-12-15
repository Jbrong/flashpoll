import { type ChangeEvent, type FormEvent, useState } from 'react';
import CreatedLinks from '../components/CreatedLinks';
import ErrorMessage from '../components/ErrorMessage';
import KindSwitch from '../components/KindSwitch';
import { api, toError } from '../lib/api';
import { formatDateTime } from '../lib/time';
import type { BoardExpiryDays, CreateBoardResponse } from '../lib/types';

export const DEFAULT_COLUMNS = ['Keep', 'Change', 'Try Next Time', 'Needs'];
const MIN_COLUMNS = 2;
const MAX_COLUMNS = 6;
const MIN_VOTES = 1;
const MAX_VOTES = 10;

const EXPIRY_OPTIONS: { value: BoardExpiryDays; label: string }[] = [
  { value: 7, label: '7 days' },
  { value: 14, label: '14 days' },
  { value: 30, label: '30 days' },
];

interface Column {
  // A stable key so React keeps each input's focus while columns are moved.
  key: number;
  name: string;
}

interface FormState {
  title: string;
  note: string;
  columns: Column[];
  allowAnonymous: boolean;
  votes: string;
  expiresInDays: BoardExpiryDays;
}

let nextKey = 0;
const column = (name = ''): Column => ({ key: nextKey++, name });
const initialForm = (): FormState => ({
  title: '',
  note: '',
  columns: DEFAULT_COLUMNS.map((name) => column(name)),
  allowAnonymous: true,
  votes: '5',
  expiresInDays: 14,
});

function validate(form: FormState): string | null {
  const names = form.columns.map((c) => c.name.trim());
  if (!form.title.trim()) return 'Enter a title.';
  if (names.some((name) => !name)) return 'Name every column, or remove the empty ones.';
  if (new Set(names.map((name) => name.toLowerCase())).size !== names.length) {
    return 'Each column needs a different name.';
  }
  const votes = Number(form.votes);
  if (!Number.isInteger(votes) || votes < MIN_VOTES || votes > MAX_VOTES) {
    return 'Votes per person must be a whole number from 1 to 10.';
  }
  return null;
}

export default function CreateBoardPage() {
  const [form, setForm] = useState<FormState>(initialForm);
  const [error, setError] = useState<Error | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [created, setCreated] = useState<CreateBoardResponse | null>(null);

  const update =
    (field: 'title' | 'note' | 'votes') =>
    (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setForm((f) => ({ ...f, [field]: e.target.value }));
  const setColumns = (change: (columns: Column[]) => Column[]) =>
    setForm((f) => ({ ...f, columns: change(f.columns) }));
  const renameColumn = (key: number, name: string) =>
    setColumns((cols) => cols.map((c) => (c.key === key ? { ...c, name } : c)));
  const moveColumn = (index: number, by: -1 | 1) =>
    setColumns((cols) => {
      const next = [...cols];
      const [moved] = next.splice(index, 1);
      next.splice(index + by, 0, moved!);
      return next;
    });

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const problem = validate(form);
    if (problem) {
      setError(new Error(problem));
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      setCreated(
        await api.createBoard({
          title: form.title.trim(),
          note: form.note.trim(),
          columns: form.columns.map((c) => c.name.trim()),
          allow_anonymous: form.allowAnonymous,
          votes_per_participant: Number(form.votes),
          expires_in_days: form.expiresInDays,
        }),
      );
    } catch (err) {
      setError(toError(err));
    } finally {
      setSubmitting(false);
    }
  }

  if (created) {
    return (
      <CreatedLinks
        title="Your board is live"
        subtitle={`It closes ${formatDateTime(created.expires_at)} and is deleted a day later.`}
        adminWarning="Save your admin link now. It's shown only once, and it's the only way to lock, moderate, export or delete this board."
        shareUrl={created.share_url}
        shareHint="Send this to participants, e.g. in your group chat."
        adminUrl={created.admin_url}
        adminHint="Keep this private. Bookmark it or paste it somewhere safe."
        openPath={`/b/${created.board_id}`}
        openLabel="Open board"
        resetLabel="Create another"
        onReset={() => {
          setCreated(null);
          setForm(initialForm());
        }}
      />
    );
  }

  return (
    <form onSubmit={submit} noValidate>
      <KindSwitch />
      <h1>Create a retro board</h1>
      <p className="muted lede">
        People post short cards into columns, comment and vote. No accounts.
      </p>

      <div className="field">
        <label htmlFor="title">Title</label>
        <input
          id="title"
          value={form.title}
          onChange={update('title')}
          maxLength={200}
          placeholder="Dec 13 Softball Clinic: what should we do differently?"
          autoFocus
        />
      </div>

      <div className="field">
        <label htmlFor="note">
          Note for participants <span className="optional">(optional)</span>
        </label>
        <textarea
          id="note"
          value={form.note}
          onChange={update('note')}
          maxLength={1000}
          rows={3}
          placeholder="About the event, not people. No notes about individual players."
        />
      </div>

      <fieldset className="field">
        <legend>Columns</legend>
        <ol className="column-editor">
          {form.columns.map((col, i) => (
            <li key={col.key} className="option-row">
              <input
                aria-label={`Column ${i + 1}`}
                value={col.name}
                onChange={(e) => renameColumn(col.key, e.target.value)}
                maxLength={40}
                placeholder={`Column ${i + 1}`}
              />
              <button
                type="button"
                className="icon-button"
                aria-label={`Move column ${i + 1} up`}
                onClick={() => moveColumn(i, -1)}
                disabled={i === 0}
              >
                ↑
              </button>
              <button
                type="button"
                className="icon-button"
                aria-label={`Move column ${i + 1} down`}
                onClick={() => moveColumn(i, 1)}
                disabled={i === form.columns.length - 1}
              >
                ↓
              </button>
              <button
                type="button"
                className="icon-button"
                aria-label={`Remove column ${i + 1}`}
                onClick={() => setColumns((cols) => cols.filter((c) => c.key !== col.key))}
                disabled={form.columns.length <= MIN_COLUMNS}
              >
                ×
              </button>
            </li>
          ))}
        </ol>
        {form.columns.length < MAX_COLUMNS && (
          <button
            type="button"
            className="link-button"
            onClick={() => setColumns((cols) => [...cols, column()])}
          >
            + Add column
          </button>
        )}
        <p className="hint">2 to 6 columns.</p>
      </fieldset>

      <div className="field">
        <label className="checkbox">
          <input
            type="checkbox"
            checked={form.allowAnonymous}
            onChange={(e) => setForm((f) => ({ ...f, allowAnonymous: e.target.checked }))}
          />
          <span>
            Allow anonymous cards and comments
            <span className="hint">Otherwise everyone posts under a display name.</span>
          </span>
        </label>
      </div>

      <div className="field">
        <label htmlFor="votes">Votes per person</label>
        <input
          id="votes"
          className="narrow"
          type="number"
          inputMode="numeric"
          min={MIN_VOTES}
          max={MAX_VOTES}
          value={form.votes}
          onChange={update('votes')}
        />
        <p className="hint">1 to 10. One vote per card.</p>
      </div>

      <fieldset className="field">
        <legend>Closes after</legend>
        <div className="segmented three">
          {EXPIRY_OPTIONS.map((option) => (
            <label
              key={option.value}
              className={form.expiresInDays === option.value ? 'selected' : ''}
            >
              <input
                type="radio"
                name="expiry"
                value={option.value}
                checked={form.expiresInDays === option.value}
                onChange={() => setForm((f) => ({ ...f, expiresInDays: option.value }))}
              />
              {option.label}
            </label>
          ))}
        </div>
        <p className="hint">Everything is deleted a day after it closes.</p>
      </fieldset>

      <ErrorMessage error={error} />
      <button type="submit" className="button primary wide" disabled={submitting}>
        {submitting ? 'Creating…' : 'Create board'}
      </button>
    </form>
  );
}
