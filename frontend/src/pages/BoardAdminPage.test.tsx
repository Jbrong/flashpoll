import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { adminBoard, card } from '../test/boards';
import { apiError, mockApi } from '../test/mockApi';
import { renderAt } from '../test/renderAt';

const cards = [
  card({ card_id: 'a', text: 'Low votes', votes: 1 }),
  card({
    card_id: 'b',
    text: 'High votes',
    votes: 4,
    author: null,
    comments: [{ comment_id: 'm1', text: 'Rude comment', author: null, created_at: '' }],
  }),
];

afterEach(() => vi.unstubAllGlobals());

async function open(routes: Parameters<typeof mockApi>[0] = {}) {
  const api = mockApi({ 'GET /api/admin/board': adminBoard({ cards }), ...routes });
  renderAt('/b/admin#secret-token');
  await screen.findByRole('heading', { name: 'Dec 13 Softball Clinic' });
  return api;
}

describe('BoardAdminPage', () => {
  it('loads with the token from the fragment and sorts by votes', async () => {
    const api = await open();
    expect(api.requests[0]!.headers['X-Admin-Token']).toBe('secret-token');
    expect(screen.getAllByRole('article').map((a) => a.querySelector('.vote-count')!.textContent)).toEqual([
      '4 votes',
      '1 vote',
    ]);
    const user = userEvent.setup();
    await user.click(screen.getByLabelText('Sort by votes'));
    expect(screen.getAllByRole('article')[0]).toHaveTextContent('Low votes');
    expect(screen.queryByText('Anonymous')).not.toBeInTheDocument();
  });

  it('rejects a missing or invalid token', async () => {
    const api = mockApi({ 'GET /api/admin/board': apiError(401, 'unauthorized') });
    renderAt('/b/admin');
    expect(screen.getByRole('heading', { name: 'Admin link not valid' })).toBeInTheDocument();
    expect(api).not.toHaveBeenCalled();
  });

  it('locks, unlocks and hides votes', async () => {
    const api = await open({
      'POST /api/admin/board/lock': adminBoard({ cards, locked: true, status: 'locked' }),
      'POST /api/admin/board/unlock': adminBoard({ cards }),
      'PATCH /api/admin/board': (request) => adminBoard({ cards, hide_votes: request.body.hide_votes }),
    });
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Lock board' }));
    expect(await screen.findByText(/Locked by the organizer/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Unlock board' }));
    expect(await screen.findByRole('button', { name: 'Lock board' })).toBeInTheDocument();

    await user.click(screen.getByLabelText('Hide votes until locked'));
    expect(await screen.findByLabelText('Hide votes until locked')).toBeChecked();
    expect(api.requests.find((r) => r.method === 'PATCH')!.body).toEqual({ hide_votes: true });
  });

  it('moderates cards and comments', async () => {
    const api = await open({
      'DELETE /api/admin/board/cards/b/comments/m1': { status: 204 },
      'DELETE /api/admin/board/cards/a': { status: 204 },
    });
    const user = userEvent.setup();
    const [high, low] = screen.getAllByRole('article');
    await user.click(within(high!).getByRole('button', { name: 'Comments (1)' }));
    await user.click(within(high!).getByRole('button', { name: /Delete comment: Rude comment/ }));
    await user.click(within(low!).getByRole('button', { name: 'Delete card' }));
    await user.click(within(low!).getByRole('button', { name: 'Yes, delete' }));
    expect(api.requests.filter((r) => r.method === 'DELETE').map((r) => r.path)).toEqual([
      '/api/admin/board/cards/b/comments/m1',
      '/api/admin/board/cards/a',
    ]);
    expect(api.requests.every((r) => r.headers['X-Admin-Token'] === 'secret-token')).toBe(true);
  });

  it('exports CSV and Markdown as downloads', async () => {
    const createObjectURL = vi.fn(() => 'blob:export');
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() }));
    const clicks: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      clicks.push(this.download);
    });
    const api = await open({ 'GET /api/admin/board/export': { status: 200, body: 'Column,Card text\r\n' } });
    const user = userEvent.setup();

    await user.click(screen.getByRole('button', { name: 'Download CSV' }));
    await user.click(screen.getByRole('button', { name: 'Download Markdown' }));

    expect(clicks).toEqual(['flashpoll-board-Xk3_9aQzLm2P.csv', 'flashpoll-board-Xk3_9aQzLm2P.md']);
    const exports = api.requests.filter((r) => r.path === '/api/admin/board/export');
    expect(exports.map((r) => r.query.format)).toEqual(['csv', 'md']);
    // The admin token goes in a header, never the URL.
    expect(exports.every((r) => !JSON.stringify(r.query).includes('secret'))).toBe(true);
  });

  it('deletes only after confirmation', async () => {
    const api = await open({ 'DELETE /api/admin/board': { status: 204 } });
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Delete board' }));
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(api.requests.some((r) => r.method === 'DELETE')).toBe(false);
    await user.click(screen.getByRole('button', { name: 'Delete board' }));
    await user.click(screen.getByRole('button', { name: 'Yes, delete forever' }));
    expect(await screen.findByRole('heading', { name: 'Board deleted' })).toBeInTheDocument();
  });
});
