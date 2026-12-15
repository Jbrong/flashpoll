import type {
  AdminBoard,
  AdminPoll,
  Board,
  BoardCard,
  BoardComment,
  CreateBoardRequest,
  CreateBoardResponse,
  CreateCardRequest,
  CreateCommentRequest,
  CreatePollRequest,
  CreatePollResponse,
  ErrorCode,
  ExportFormat,
  FieldError,
  Participant,
  Poll,
  ResultsResponse,
  VoteResponse,
} from './types';
import { getVoterToken } from './voterToken';

const BASE_URL: string = import.meta.env.VITE_API_URL ?? '';

export class ApiError extends Error {
  readonly status: number;
  readonly code: ErrorCode;
  readonly fields: FieldError[];

  constructor(status: number, code: ErrorCode, message: string, fields: FieldError[] = []) {
    super(message);
    this.status = status;
    this.code = code;
    this.fields = fields;
  }
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  headers?: Record<string, string>;
  /** Return the response body as text (file exports) instead of parsing JSON. */
  text?: boolean;
}

interface ErrorBody {
  error?: { code?: ErrorCode; message?: string; fields?: FieldError[] };
}

async function request<T>(
  path: string,
  { method = 'GET', body, headers = {}, text = false }: RequestOptions = {},
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      method,
      headers: { ...(body ? { 'Content-Type': 'application/json' } : {}), ...headers },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, 'network_error', "Couldn't reach Flashpoll. Check your connection.");
  }

  if (response.status === 204) return undefined as T;
  if (text && response.ok) return (await response.text()) as T;
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const error = (data as ErrorBody | null)?.error ?? {};
    throw new ApiError(
      response.status,
      error.code ?? 'internal_error',
      error.message ?? 'Something went wrong',
      error.fields ?? [],
    );
  }
  return data as T;
}

const voter = () => ({ 'X-Voter-Token': getVoterToken() });
const admin = (token: string) => ({ 'X-Admin-Token': token });
const pollPath = (pollId: string) => `/api/polls/${encodeURIComponent(pollId)}`;
const boardPath = (boardId: string) => `/api/boards/${encodeURIComponent(boardId)}`;
const cardPath = (boardId: string, cardId: string) =>
  `${boardPath(boardId)}/cards/${encodeURIComponent(cardId)}`;
const adminCardPath = (cardId: string) => `/api/admin/board/cards/${encodeURIComponent(cardId)}`;

/** A cache-busting value: after our own write we want the board as it is now, not CloudFront's
 * copy from up to 2 seconds ago (docs/spec.md, 6.6). */
const freshKey = () => Math.random().toString(36).slice(2, 10);

export const api = {
  createPoll: (poll: CreatePollRequest) =>
    request<CreatePollResponse>('/api/polls', { method: 'POST', body: poll }),
  getPoll: (pollId: string) => request<Poll>(pollPath(pollId), { headers: voter() }),
  getResults: (pollId: string) =>
    request<ResultsResponse>(`${pollPath(pollId)}/results`, { headers: voter() }),
  vote: (pollId: string, optionIndex: number) =>
    request<VoteResponse>(`${pollPath(pollId)}/votes`, {
      method: 'POST',
      body: { option_index: optionIndex },
      headers: voter(),
    }),
  getAdminPoll: (token: string) => request<AdminPoll>('/api/admin/poll', { headers: admin(token) }),
  closePoll: (token: string) =>
    request<AdminPoll>('/api/admin/poll/close', { method: 'POST', headers: admin(token) }),
  deletePoll: (token: string) =>
    request<void>('/api/admin/poll', { method: 'DELETE', headers: admin(token) }),

  // --- retro boards ---
  createBoard: (board: CreateBoardRequest) =>
    request<CreateBoardResponse>('/api/boards', { method: 'POST', body: board }),
  /** The public snapshot. `fresh` skips the CDN cache; use it right after your own change. */
  getBoard: (boardId: string, { fresh = false }: { fresh?: boolean } = {}) =>
    request<Board>(fresh ? `${boardPath(boardId)}?fresh=${freshKey()}` : boardPath(boardId)),
  getMe: (boardId: string) => request<Participant>(`${boardPath(boardId)}/me`, { headers: voter() }),
  addCard: (boardId: string, card: CreateCardRequest) =>
    request<BoardCard>(`${boardPath(boardId)}/cards`, { method: 'POST', body: card, headers: voter() }),
  editCard: (boardId: string, cardId: string, text: string) =>
    request<BoardCard>(cardPath(boardId, cardId), { method: 'PATCH', body: { text }, headers: voter() }),
  deleteCard: (boardId: string, cardId: string) =>
    request<void>(cardPath(boardId, cardId), { method: 'DELETE', headers: voter() }),
  addComment: (boardId: string, cardId: string, comment: CreateCommentRequest) =>
    request<BoardComment>(`${cardPath(boardId, cardId)}/comments`, {
      method: 'POST',
      body: comment,
      headers: voter(),
    }),
  voteCard: (boardId: string, cardId: string) =>
    request<Participant>(`${cardPath(boardId, cardId)}/vote`, { method: 'PUT', headers: voter() }),
  unvoteCard: (boardId: string, cardId: string) =>
    request<Participant>(`${cardPath(boardId, cardId)}/vote`, { method: 'DELETE', headers: voter() }),

  getAdminBoard: (token: string) => request<AdminBoard>('/api/admin/board', { headers: admin(token) }),
  lockBoard: (token: string, locked: boolean) =>
    request<AdminBoard>(`/api/admin/board/${locked ? 'lock' : 'unlock'}`, {
      method: 'POST',
      headers: admin(token),
    }),
  setHideVotes: (token: string, hideVotes: boolean) =>
    request<AdminBoard>('/api/admin/board', {
      method: 'PATCH',
      body: { hide_votes: hideVotes },
      headers: admin(token),
    }),
  moderateCard: (token: string, cardId: string) =>
    request<void>(adminCardPath(cardId), { method: 'DELETE', headers: admin(token) }),
  moderateComment: (token: string, cardId: string, commentId: string) =>
    request<void>(`${adminCardPath(cardId)}/comments/${encodeURIComponent(commentId)}`, {
      method: 'DELETE',
      headers: admin(token),
    }),
  exportBoard: (token: string, format: ExportFormat) =>
    request<string>(`/api/admin/board/export?format=${format}`, { headers: admin(token), text: true }),
  deleteBoard: (token: string) =>
    request<void>('/api/admin/board', { method: 'DELETE', headers: admin(token) }),
};

/** Narrow an unknown caught value to something with a user-facing message. */
export function toError(err: unknown): Error {
  return err instanceof Error ? err : new Error(String(err));
}
