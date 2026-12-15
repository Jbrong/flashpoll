import { useCallback, useEffect, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import BoardCardItem from '../components/BoardCardItem';
import BoardColumns from '../components/BoardColumns';
import CopyField from '../components/CopyField';
import ErrorMessage from '../components/ErrorMessage';
import { ApiError, api, toError } from '../lib/api';
import { formatDateTime } from '../lib/time';
import type { AdminBoard, BoardCard, ExportFormat } from '../lib/types';
import { usePolling } from '../lib/usePolling';
import { statusLine } from './BoardPage';
import NotFoundPage from './NotFoundPage';
import { REFRESH_MS } from './PollPage';

const EXPORTS: Record<ExportFormat, { label: string; type: string }> = {
  csv: { label: 'Download CSV', type: 'text/csv' },
  md: { label: 'Download Markdown', type: 'text/markdown' },
};

/** Save text as a file without putting the admin token in a URL. */
function download(text: string, filename: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export const byVotes = (cards: BoardCard[]) =>
  [...cards].sort((a, b) => (b.votes ?? 0) - (a.votes ?? 0));

export default function BoardAdminPage() {
  // The token lives in the URL fragment so it is never sent to the server (docs/spec.md, 1.2).
  const token = useLocation().hash.slice(1);
  const [board, setBoard] = useState<AdminBoard | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [actionError, setActionError] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const [sortByVotes, setSortByVotes] = useState(true);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleted, setDeleted] = useState(false);

  const load = useCallback(async () => {
    try {
      setBoard(await api.getAdminBoard(token));
      setError(null);
    } catch (err) {
      setError(toError(err));
    }
  }, [token]);

  useEffect(() => {
    if (token) load();
  }, [token, load]);

  usePolling(load, REFRESH_MS, Boolean(board) && board?.status !== 'closed' && !deleted);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setActionError(null);
    try {
      await action();
    } catch (err) {
      setActionError(toError(err));
    } finally {
      setBusy(false);
    }
  }

  const exportAs = (format: ExportFormat) =>
    run(async () => {
      const text = await api.exportBoard(token, format);
      download(text, `flashpoll-board-${board!.board_id}.${format}`, EXPORTS[format].type);
    });

  if (!token || (error instanceof ApiError && (error.status === 401 || error.status === 404))) {
    return (
      <NotFoundPage
        title="Admin link not valid"
        message="This admin link is incomplete, or the board has been deleted."
      />
    );
  }
  if (deleted) {
    return (
      <div className="empty-state">
        <h1>Board deleted</h1>
        <p className="muted">The board, its cards, comments and votes are gone for good.</p>
        <Link to="/b/new" className="button">
          Create a board
        </Link>
      </div>
    );
  }
  if (error && !board) return <ErrorMessage error={error} />;
  if (!board) return <p className="muted">Loading…</p>;

  const closed = board.status === 'closed';
  const totalVotes = board.cards.reduce((sum, card) => sum + (card.votes ?? 0), 0);

  return (
    <div className="board admin">
      <p className="eyebrow">Admin</p>
      <h1>{board.title}</h1>
      <p className={`status ${board.status === 'open' ? 'open' : ''}`}>{statusLine(board)}</p>
      {board.note && <p className="board-note">{board.note}</p>}

      <ErrorMessage error={actionError} />
      <div className="admin-controls">
        {!closed && (
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={() => run(async () => setBoard(await api.lockBoard(token, !board.locked)))}
          >
            {board.locked ? 'Unlock board' : 'Lock board'}
          </button>
        )}
        <label className="checkbox inline">
          <input
            type="checkbox"
            checked={board.hide_votes}
            disabled={busy}
            onChange={(e) => run(async () => setBoard(await api.setHideVotes(token, e.target.checked)))}
          />
          Hide votes until locked
        </label>
        <label className="checkbox inline">
          <input type="checkbox" checked={sortByVotes} onChange={(e) => setSortByVotes(e.target.checked)} />
          Sort by votes
        </label>
      </div>

      <p className="muted">
        {board.cards.length} {board.cards.length === 1 ? 'card' : 'cards'} · {totalVotes}{' '}
        {totalVotes === 1 ? 'vote' : 'votes'}
        {board.votes_hidden && ' · participants can’t see counts yet'}
      </p>

      <BoardColumns
        columns={board.columns}
        cards={sortByVotes ? byVotes(board.cards) : board.cards}
        renderCard={(card) => (
          <BoardCardItem
            mode="admin"
            card={card}
            onModerateCard={async () => {
              await api.moderateCard(token, card.card_id);
              await load();
            }}
            onModerateComment={async (comment) => {
              await api.moderateComment(token, card.card_id, comment.comment_id);
              await load();
            }}
          />
        )}
      />

      <section className="admin-section" aria-labelledby="export-heading">
        <h2 id="export-heading">Export</h2>
        <p className="hint">
          Cards sorted by votes in each column, with comments. Anonymous posts say “Anonymous”.
        </p>
        <div className="actions tight">
          {(Object.keys(EXPORTS) as ExportFormat[]).map((format) => (
            <button
              key={format}
              type="button"
              className="button secondary"
              disabled={busy}
              onClick={() => exportAs(format)}
            >
              {EXPORTS[format].label}
            </button>
          ))}
        </div>
      </section>

      <CopyField label="Share link" value={`${window.location.origin}/b/${board.board_id}`} />

      <dl className="details">
        <div>
          <dt>Votes per person</dt>
          <dd>{board.votes_per_participant}</dd>
        </div>
        <div>
          <dt>Anonymous posts</dt>
          <dd>{board.allow_anonymous ? 'Allowed' : 'Not allowed'}</dd>
        </div>
        <div>
          <dt>{closed ? 'Closed' : 'Closes'}</dt>
          <dd>{formatDateTime(board.expires_at)}</dd>
        </div>
        <div>
          <dt>Auto-deletes</dt>
          <dd>{formatDateTime(board.deletes_at)}</dd>
        </div>
      </dl>

      <div className="actions">
        {confirmingDelete ? (
          <>
            <button
              type="button"
              className="button danger"
              disabled={busy}
              onClick={() =>
                run(async () => {
                  await api.deleteBoard(token);
                  setDeleted(true);
                })
              }
            >
              Yes, delete forever
            </button>
            <button type="button" className="button secondary" onClick={() => setConfirmingDelete(false)}>
              Cancel
            </button>
          </>
        ) : (
          <button
            type="button"
            className="button danger-outline"
            onClick={() => setConfirmingDelete(true)}
            disabled={busy}
          >
            Delete board
          </button>
        )}
      </div>
    </div>
  );
}
