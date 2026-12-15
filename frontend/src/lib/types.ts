// API contract types. Mirror backend/flashpoll/models.py and docs/spec.md, section 2.

export type VoteControl = 'open' | 'one_per_browser' | 'one_per_ip';
export type ResultsVisibility = 'live' | 'after_voting' | 'private';
export type PollStatus = 'open' | 'closed';

export interface CreatePollRequest {
  question: string;
  options: string[];
  expires_in_minutes: number;
  vote_control: VoteControl;
  results_visibility: ResultsVisibility;
}

export interface CreatePollResponse {
  poll_id: string;
  admin_token: string;
  share_url: string;
  admin_url: string;
  expires_at: string;
}

export interface Results {
  total_votes: number;
  counts: number[];
}

export interface ResultsResponse extends Results {
  status: PollStatus;
}

export interface Poll {
  poll_id: string;
  question: string;
  options: string[];
  vote_control: VoteControl;
  results_visibility: ResultsVisibility;
  created_at: string;
  expires_at: string;
  status: PollStatus;
  has_voted: boolean;
  results_available: boolean;
}

export interface AdminPoll extends Poll {
  results: Results;
  deletes_at: string;
}

export interface VoteResponse {
  results: Results | null;
}

export type ErrorCode =
  | 'unauthorized'
  | 'results_hidden'
  | 'poll_not_found'
  | 'board_not_found'
  | 'card_not_found'
  | 'comment_not_found'
  | 'not_owner'
  | 'board_locked'
  | 'board_closed'
  | 'vote_limit_reached'
  | 'limit_reached'
  | 'not_found'
  | 'poll_closed'
  | 'already_voted'
  | 'invalid_request'
  | 'busy'
  | 'forbidden'
  | 'internal_error'
  | 'network_error';

export interface FieldError {
  loc: string[];
  message: string;
}

// --- retro boards (docs/spec.md, section 6) ---------------------------------

export type BoardStatus = 'open' | 'locked' | 'closed';
export type BoardExpiryDays = 7 | 14 | 30;

export interface CreateBoardRequest {
  title: string;
  note: string;
  columns: string[];
  allow_anonymous: boolean;
  votes_per_participant: number;
  expires_in_days: BoardExpiryDays;
}

export interface CreateBoardResponse {
  board_id: string;
  admin_token: string;
  share_url: string;
  admin_url: string;
  expires_at: string;
}

export interface BoardColumn {
  id: string;
  name: string;
}

export interface BoardComment {
  comment_id: string;
  text: string;
  /** null means Anonymous */
  author: string | null;
  created_at: string;
}

export interface BoardCard {
  card_id: string;
  column_id: string;
  text: string;
  /** null means Anonymous */
  author: string | null;
  created_at: string;
  edited: boolean;
  /** null while votes are hidden */
  votes: number | null;
  comments: BoardComment[];
}

export interface Board {
  board_id: string;
  title: string;
  note: string;
  columns: BoardColumn[];
  allow_anonymous: boolean;
  votes_per_participant: number;
  created_at: string;
  expires_at: string;
  status: BoardStatus;
  votes_hidden: boolean;
  cards: BoardCard[];
}

export interface AdminBoard extends Board {
  locked: boolean;
  hide_votes: boolean;
  deletes_at: string;
}

export interface Participant {
  votes: string[];
  votes_left: number;
  my_cards: string[];
}

export interface Authorship {
  author_name: string | null;
  anonymous: boolean;
}

export interface CreateCardRequest extends Authorship {
  column_id: string;
  text: string;
}

export type CreateCommentRequest = Authorship & { text: string };

export type ExportFormat = 'csv' | 'md';
