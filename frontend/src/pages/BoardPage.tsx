import { useCallback, useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import BoardCardItem from '../components/BoardCardItem';
import BoardColumns, { byVotes } from '../components/BoardColumns';
import CopyField from '../components/CopyField';
import ErrorMessage from '../components/ErrorMessage';
import NameControl from '../components/NameControl';
import PostForm from '../components/PostForm';
import { ApiError, api, toError } from '../lib/api';
import { getDisplayName, markNamePromptSeen, setDisplayName, shouldPromptForName } from '../lib/displayName';
import { timeUntil } from '../lib/time';
import type { Board, BoardStatus, Participant } from '../lib/types';
import { useBoardRefresh } from '../lib/useBoardRefresh';
import NotFoundPage from './NotFoundPage';

const STATUS_TEXT: Record<Exclude<BoardStatus, 'open'>, string> = {
  locked: 'Locked by the organizer. You can read the board but not change it.',
  closed: 'This board has closed.',
};

const NAME_INPUT_ID = 'display-name';

export function statusLine(board: Board): string {
  return board.status === 'open' ? `Open · closes in ${timeUntil(board.expires_at)}` : STATUS_TEXT[board.status];
}

export default function BoardPage() {
  const { boardId = '' } = useParams();
  const [board, setBoard] = useState<Board | null>(null);
  const [me, setMe] = useState<Participant | null>(null);
  const [loadError, setLoadError] = useState<Error | null>(null);
  const [actionError, setActionError] = useState<Error | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [name, setName] = useState(getDisplayName);
  const [namePrompt, setNamePrompt] = useState(shouldPromptForName);

  const load = useCallback(
    async ({ fresh = false, withMe = false } = {}) => {
      const [nextBoard, nextMe] = await Promise.all([
        api.getBoard(boardId, { fresh }),
        withMe ? api.getMe(boardId) : Promise.resolve(null),
      ]);
      setBoard(nextBoard);
      if (nextMe) setMe(nextMe);
    },
    [boardId],
  );

  // Background refreshes keep showing the last board on a blip; only a deleted board matters.
  const onBackgroundError = (err: unknown) => {
    if (err instanceof ApiError && err.status === 404) setLoadError(err);
  };

  useEffect(() => {
    setBoard(null);
    setMe(null);
    setLoadError(null);
    load({ withMe: true }).catch((err) => setLoadError(toError(err)));
  }, [load]);

  useBoardRefresh(() => load().catch(onBackgroundError), board !== null && board.status !== 'closed');

  /** After our own change: fetch past the CDN cache so it shows up immediately. */
  const afterWrite = () => load({ fresh: true, withMe: true }).catch(onBackgroundError);

  async function refreshNow() {
    setRefreshing(true);
    try {
      await load({ withMe: true });
      setActionError(null);
    } catch (err) {
      setActionError(toError(err));
    } finally {
      setRefreshing(false);
    }
  }

  const saveName = (value: string) => {
    setName(value);
    setDisplayName(value);
  };
  const dismissPrompt = () => {
    setNamePrompt(false);
    markNamePromptSeen();
  };
  /** Open the name control at the top and put the cursor in it. */
  const askForName = () => {
    setNamePrompt(true);
    requestAnimationFrame(() => document.getElementById(NAME_INPUT_ID)?.focus());
  };
  const authorship = (anonymous: boolean) => ({
    anonymous,
    author_name: anonymous ? null : name.trim(),
  });

  if (loadError instanceof ApiError && loadError.status === 404) {
    return (
      <NotFoundPage
        title="Board not found"
        message="This board doesn't exist, or it expired and was deleted."
      />
    );
  }
  if (loadError && !board) return <ErrorMessage error={loadError} />;
  if (!board) return <p className="muted">Loading…</p>;

  const open = board.status === 'open';
  const votes = new Set(me?.votes ?? []);
  const mine = new Set(me?.my_cards ?? []);
  const votesLeft = me?.votes_left ?? board.votes_per_participant;

  return (
    <div className="board">
      <h1>{board.title}</h1>
      <p className={`status ${board.status === 'open' ? 'open' : ''}`}>{statusLine(board)}</p>
      {board.note && <p className="board-note">{board.note}</p>}

      <div className="board-toolbar">
        <p className="votes-left" aria-live="polite">
          <strong>{votesLeft}</strong> of {board.votes_per_participant} votes left
          {board.votes_hidden && <span className="muted"> · counts hidden until the board is locked</span>}
        </p>
        <button type="button" className="button secondary small" onClick={refreshNow} disabled={refreshing}>
          {refreshing ? 'Refreshing…' : 'Refresh'}
        </button>
      </div>

      {open && (
        <NameControl
          name={name}
          onSave={saveName}
          prompt={namePrompt}
          onDismissPrompt={dismissPrompt}
          required={!board.allow_anonymous}
          inputId={NAME_INPUT_ID}
        />
      )}

      <ErrorMessage error={actionError} />

      <BoardColumns
        columns={board.columns}
        cards={byVotes(board.cards)}
        renderCard={(card) => (
          <BoardCardItem
            mode="participant"
            card={card}
            open={open}
            allowAnonymous={board.allow_anonymous}
            name={name}
            onNameNeeded={askForName}
            mine={mine.has(card.card_id)}
            voted={votes.has(card.card_id)}
            votesLeft={votesLeft}
            onVote={async (vote) => {
              const next = vote
                ? await api.voteCard(board.board_id, card.card_id)
                : await api.unvoteCard(board.board_id, card.card_id);
              setMe(next);
              await afterWrite();
            }}
            onEdit={async (text) => {
              await api.editCard(board.board_id, card.card_id, text);
              await afterWrite();
            }}
            onDelete={async () => {
              await api.deleteCard(board.board_id, card.card_id);
              await afterWrite();
            }}
            onComment={async (text, anonymous) => {
              await api.addComment(board.board_id, card.card_id, { text, ...authorship(anonymous) });
              await afterWrite();
            }}
          />
        )}
        renderFooter={(column) =>
          open && (
            <PostForm
              label={`Add a card to ${column.name}`}
              placeholder="Add a card"
              submitLabel="Add card"
              allowAnonymous={board.allow_anonymous}
              name={name}
              onNameNeeded={askForName}
              onSubmit={async (text, anonymous) => {
                const card = await api.addCard(board.board_id, {
                  column_id: column.id,
                  text,
                  ...authorship(anonymous),
                });
                // Show it straight away, then sync.
                setBoard((b) => b && { ...b, cards: [...b.cards, card] });
                setMe((m) => m && { ...m, my_cards: [...m.my_cards, card.card_id] });
                await afterWrite();
              }}
            />
          )
        }
      />

      {open && <CopyField label="Share this board" value={`${window.location.origin}/b/${board.board_id}`} />}
    </div>
  );
}
