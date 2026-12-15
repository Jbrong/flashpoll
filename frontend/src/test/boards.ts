import type { AdminBoard, Board, BoardCard, Participant } from '../lib/types';

export const BOARD_ID = 'Xk3_9aQzLm2P';
export const boardPath = `/api/boards/${BOARD_ID}`;

export const card = (overrides: Partial<BoardCard> = {}): BoardCard => ({
  card_id: 'card0001',
  column_id: 'c0',
  text: 'Stations were great',
  author: 'Sam',
  created_at: '2026-12-13T18:00:00Z',
  edited: false,
  votes: 0,
  comments: [],
  ...overrides,
});

export const board = (overrides: Partial<Board> = {}): Board => ({
  board_id: BOARD_ID,
  title: 'Dec 13 Softball Clinic',
  note: 'About the event, not people.',
  columns: [
    { id: 'c0', name: 'Keep' },
    { id: 'c1', name: 'Change' },
    { id: 'c2', name: 'Try Next Time' },
    { id: 'c3', name: 'Needs' },
  ],
  allow_anonymous: true,
  votes_per_participant: 5,
  created_at: '2026-12-13T18:00:00Z',
  expires_at: '2099-01-01T00:00:00Z',
  status: 'open',
  votes_hidden: false,
  cards: [],
  ...overrides,
});

export const adminBoard = (overrides: Partial<AdminBoard> = {}): AdminBoard => ({
  ...board(),
  locked: false,
  hide_votes: false,
  deletes_at: '2099-01-02T00:00:00Z',
  ...overrides,
});

export const me = (overrides: Partial<Participant> = {}): Participant => ({
  votes: [],
  votes_left: 5,
  my_cards: [],
  ...overrides,
});

/** Make useMediaQuery report a wide screen. */
export function stubWideScreen(wide: boolean) {
  window.matchMedia = ((query: string) => ({
    matches: wide,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as unknown as typeof window.matchMedia;
}
