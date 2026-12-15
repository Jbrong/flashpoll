import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ACTIVE_REFRESH_MS, IDLE_AFTER_MS, IDLE_REFRESH_MS } from '../lib/useBoardRefresh';
import { BOARD_ID, board, boardPath, card, me, stubWideScreen } from '../test/boards';
import { apiError, mockApi } from '../test/mockApi';
import { renderAt } from '../test/renderAt';

const url = `/b/${BOARD_ID}`;

afterEach(() => {
  vi.useRealTimers();
  // @ts-expect-error jsdom has no matchMedia; tests that stub it reset it here.
  delete window.matchMedia;
});

async function open(routes: Parameters<typeof mockApi>[0] = {}) {
  const api = mockApi({
    [`GET ${boardPath}`]: board({ cards: [card()] }),
    [`GET ${boardPath}/me`]: me(),
    ...routes,
  });
  renderAt(url);
  await screen.findByRole('heading', { name: 'Dec 13 Softball Clinic' });
  return api;
}

describe('BoardPage', () => {
  it('shows the board with the note as plain text', async () => {
    await open({
      [`GET ${boardPath}`]: board({ note: '<b>Be kind</b>', cards: [card({ text: '<img src=x onerror=alert(1)>' })] }),
    });
    expect(screen.getByText('<b>Be kind</b>')).toBeInTheDocument();
    expect(screen.getByText('<img src=x onerror=alert(1)>')).toBeInTheDocument();
    expect(document.querySelector('img[src="x"]')).toBeNull();
    expect(screen.getByText(/Open · closes in/)).toBeInTheDocument();
    expect(screen.getByText('of 5 votes left', { exact: false })).toBeInTheDocument();
  });

  it('shows columns as tabs on a phone', async () => {
    await open({
      [`GET ${boardPath}`]: board({
        cards: [card(), card({ card_id: 'card0002', column_id: 'c1', text: 'Too much waiting' })],
      }),
    });
    const user = userEvent.setup();
    const tabs = screen.getAllByRole('tab');
    expect(tabs.map((tab) => tab.textContent)).toEqual(['Keep 1', 'Change 1', 'Try Next Time 0', 'Needs 0']);
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('Stations were great')).toBeInTheDocument();
    expect(screen.queryByText('Too much waiting')).not.toBeInTheDocument();

    await user.click(tabs[1]!);
    expect(screen.getByText('Too much waiting')).toBeInTheDocument();
    expect(screen.getByRole('tabpanel')).toHaveAccessibleName(/Change/);

    // Keyboard: arrows move between tabs.
    await user.keyboard('{ArrowRight}');
    expect(screen.getByRole('tab', { name: /Try Next Time/ })).toHaveFocus();
    expect(screen.getByRole('tab', { name: /Try Next Time/ })).toHaveAttribute('aria-selected', 'true');
  });

  it('shows all columns side by side on a wide screen', async () => {
    stubWideScreen(true);
    await open();
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
    expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual([
      'Keep 1',
      'Change 0',
      'Try Next Time 0',
      'Needs 0',
    ]);
  });

  it('posts a named card and re-fetches past the cache', async () => {
    const newCard = card({ card_id: 'card0002', text: 'More water breaks', author: 'Coach Sam' });
    const cards = [card()];
    const api = await open({
      [`GET ${boardPath}`]: () => board({ cards }),
      [`POST ${boardPath}/cards`]: () => {
        cards.push(newCard);
        return { status: 201, body: newCard };
      },
    });
    const user = userEvent.setup();

    // First visit: optional name prompt.
    await user.type(screen.getByLabelText(/Your display name/), 'Coach Sam');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(screen.getByText('Coach Sam')).toBeInTheDocument();
    expect(localStorage.getItem('flashpoll.displayName')).toBe('Coach Sam');

    await user.type(screen.getByLabelText('Add a card to Keep'), 'More water breaks');
    expect(screen.queryByLabelText('Post anonymously')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Add card' }));

    expect(await screen.findByText('More water breaks')).toBeInTheDocument();
    const post = api.requests.find((r) => r.method === 'POST')!;
    expect(post.body).toEqual({
      column_id: 'c0',
      text: 'More water breaks',
      author_name: 'Coach Sam',
      anonymous: false,
    });
    expect(post.headers['X-Voter-Token']).toBeTruthy();
    const refetch = api.requests.filter((r) => r.path === boardPath).at(-1)!;
    expect(refetch.query.fresh).toBeTruthy();
  });

  it('posts anonymously when there is no name, with no byline on the card', async () => {
    const anonymousCard = card({ card_id: 'card0002', text: 'Too much waiting', author: null });
    const cards = [card()];
    const api = await open({
      [`GET ${boardPath}`]: () => board({ cards }),
      [`POST ${boardPath}/cards`]: () => {
        cards.push(anonymousCard);
        return { status: 201, body: anonymousCard };
      },
    });
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Skip' }));
    await user.type(screen.getByLabelText('Add a card to Keep'), 'Too much waiting');
    await user.click(screen.getByRole('button', { name: 'Add card' }));
    const posted = (await screen.findByText('Too much waiting')).closest('article')!;
    expect(posted.querySelector('.card-byline')).toBeNull();
    expect(screen.queryByText('Anonymous')).not.toBeInTheDocument();
    expect(api.requests.find((r) => r.method === 'POST')!.body).toMatchObject({
      author_name: null,
      anonymous: true,
    });
  });

  it('sends you to the name at the top when the board needs one', async () => {
    const api = await open({ [`GET ${boardPath}`]: board({ allow_anonymous: false }) });
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Skip' }));
    await user.type(screen.getByLabelText('Add a card to Keep'), 'Hi');
    await user.click(screen.getByRole('button', { name: 'Add card' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Add your name at the top to post.');
    expect(api.requests.some((r) => r.method === 'POST')).toBe(false);
    // The only name field is the one at the top, opened and focused for them.
    expect(screen.getAllByRole('textbox', { name: /name/i })).toHaveLength(1);
    await waitFor(() => expect(screen.getByLabelText('Your display name')).toHaveFocus());
  });

  it('ranks cards by votes within each column', async () => {
    const cards = [
      card({ card_id: 'card0001', text: 'Low', votes: 1 }),
      card({ card_id: 'card0002', text: 'High', votes: 3 }),
      card({ card_id: 'card0003', text: 'Also low', votes: 1 }),
    ];
    await open({ [`GET ${boardPath}`]: () => board({ cards }) });
    const texts = () => screen.getAllByRole('article').map((a) => a.querySelector('.card-text')!.textContent);
    expect(texts()).toEqual(['High', 'Low', 'Also low']);

    // The next refresh re-ranks.
    cards[2] = { ...cards[2]!, votes: 4 };
    await userEvent.setup().click(screen.getByRole('button', { name: 'Refresh' }));
    expect(texts()).toEqual(['Also low', 'High', 'Low']);
  });

  it('keeps posting order while vote counts are hidden', async () => {
    await open({
      [`GET ${boardPath}`]: board({
        votes_hidden: true,
        cards: [card({ text: 'First', votes: null }), card({ card_id: 'card0002', text: 'Second', votes: null })],
      }),
    });
    expect(screen.getAllByRole('article').map((a) => a.querySelector('.card-text')!.textContent)).toEqual([
      'First',
      'Second',
    ]);
  });

  it('votes and shows votes left, then removes the vote', async () => {
    let current = me();
    const api = await open({
      [`GET ${boardPath}/me`]: () => current,
      [`PUT ${boardPath}/cards/card0001/vote`]: () => (current = me({ votes: ['card0001'], votes_left: 4 })),
      [`DELETE ${boardPath}/cards/card0001/vote`]: () => (current = me()),
    });
    const user = userEvent.setup();
    const vote = screen.getByRole('button', { name: /Vote/ });
    expect(vote).toHaveAttribute('aria-pressed', 'false');

    await user.click(vote);
    expect(await screen.findByRole('button', { name: /Voted/ })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText(/of 5 votes left/)).toHaveTextContent('4 of 5 votes left');

    await user.click(screen.getByRole('button', { name: /Voted/ }));
    expect(await screen.findByRole('button', { name: /Vote/ })).toHaveAttribute('aria-pressed', 'false');
    expect(api.requests.filter((r) => r.path.endsWith('/vote')).map((r) => r.method)).toEqual(['PUT', 'DELETE']);
  });

  it('disables voting with no votes left and shows hidden counts', async () => {
    await open({
      [`GET ${boardPath}`]: board({ votes_hidden: true, cards: [card({ votes: null })] }),
      [`GET ${boardPath}/me`]: me({ votes_left: 0, votes: ['other'] }),
    });
    expect(screen.getByRole('button', { name: /Vote/ })).toBeDisabled();
    expect(screen.getByText('Votes hidden')).toBeInTheDocument();
    expect(screen.getByText(/counts hidden until the board is locked/)).toBeInTheDocument();
  });

  it('lets you edit and delete only your own cards', async () => {
    const api = await open({
      [`GET ${boardPath}`]: board({
        cards: [card(), card({ card_id: 'card0002', text: 'Not mine', author: 'Alex' })],
      }),
      [`GET ${boardPath}/me`]: me({ my_cards: ['card0001'] }),
      [`PATCH ${boardPath}/cards/card0001`]: card({ text: 'Edited', edited: true }),
      [`DELETE ${boardPath}/cards/card0001`]: { status: 204 },
    });
    const user = userEvent.setup();
    const [mine, theirs] = screen.getAllByRole('article');
    expect(within(theirs!).queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument();
    expect(within(mine!).getByText('You')).toBeInTheDocument();

    await user.click(within(mine!).getByRole('button', { name: 'Edit' }));
    const box = within(mine!).getByLabelText('Edit card');
    await user.clear(box);
    await user.type(box, 'Edited');
    await user.click(within(mine!).getByRole('button', { name: 'Save' }));
    expect(api.requests.find((r) => r.method === 'PATCH')!.body).toEqual({ text: 'Edited' });

    await user.click(within(mine!).getByRole('button', { name: 'Delete' }));
    await user.click(within(mine!).getByRole('button', { name: 'Yes, delete' }));
    expect(api.requests.some((r) => r.method === 'DELETE' && r.path === `${boardPath}/cards/card0001`)).toBe(true);
  });

  it('comments on a card', async () => {
    const api = await open({
      [`GET ${boardPath}`]: board({
        cards: [card({ comments: [{ comment_id: 'm1', text: 'Agreed', author: null, created_at: '' }] })],
      }),
      [`POST ${boardPath}/cards/card0001/comments`]: { status: 201, body: {} },
    });
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Comments (1)' }));
    expect(screen.getByText('Agreed')).toBeInTheDocument();
    expect(screen.queryByText('Anonymous')).not.toBeInTheDocument();

    await user.type(screen.getByLabelText('Add a comment'), 'Same here');
    await user.click(screen.getByRole('button', { name: 'Comment' }));
    expect(api.requests.find((r) => r.method === 'POST')!.body).toEqual({
      text: 'Same here',
      author_name: null,
      anonymous: true,
    });
  });

  it('is read-only when locked', async () => {
    await open({ [`GET ${boardPath}`]: board({ status: 'locked', cards: [card()] }) });
    expect(screen.getByText(/Locked by the organizer/)).toBeInTheDocument();
    expect(screen.queryByLabelText('Add a card to Keep')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Vote/ })).toBeDisabled();
  });

  it('shows not found for a deleted board', async () => {
    mockApi({
      [`GET ${boardPath}`]: apiError(404, 'board_not_found'),
      [`GET ${boardPath}/me`]: apiError(404, 'board_not_found'),
    });
    renderAt(url);
    expect(await screen.findByRole('heading', { name: 'Board not found' })).toBeInTheDocument();
  });

  it('refreshes on demand and every 5 seconds, slowing down when idle', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const api = await open();
    const boardFetches = () => api.requests.filter((r) => r.path === boardPath).length;
    const initial = boardFetches();

    await act(() => vi.advanceTimersByTimeAsync(ACTIVE_REFRESH_MS));
    expect(boardFetches()).toBe(initial + 1);

    // After 2 idle minutes it slows to once a minute: ~10 refreshes in 10 minutes, not 120.
    await act(() => vi.advanceTimersByTimeAsync(IDLE_AFTER_MS));
    const idleStart = boardFetches();
    await act(() => vi.advanceTimersByTimeAsync(10 * IDLE_REFRESH_MS));
    expect(boardFetches() - idleStart).toBeGreaterThanOrEqual(9);
    expect(boardFetches() - idleStart).toBeLessThanOrEqual(11);

    // Activity brings back the 5-second rhythm, starting with an immediate refresh.
    const beforeActivity = boardFetches();
    act(() => document.dispatchEvent(new Event('pointerdown')));
    expect(boardFetches()).toBe(beforeActivity + 1);
    await act(() => vi.advanceTimersByTimeAsync(4 * ACTIVE_REFRESH_MS));
    expect(boardFetches()).toBe(beforeActivity + 5);
    const idleEnd = boardFetches();

    vi.useRealTimers();
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Refresh' }));
    expect(boardFetches()).toBe(idleEnd + 1);
  });
});
