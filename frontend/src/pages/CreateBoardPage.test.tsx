import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { apiError, mockApi } from '../test/mockApi';
import { renderAt } from '../test/renderAt';

const created = {
  board_id: 'Xk3_9aQzLm2P',
  admin_token: 'secret-token',
  share_url: 'https://flashpoll.dev/b/Xk3_9aQzLm2P',
  admin_url: 'https://flashpoll.dev/b/admin#secret-token',
  expires_at: '2026-12-28T18:00:00Z',
};

const columnNames = () =>
  screen.getAllByRole('textbox', { name: /^Column \d$/ }).map((input) => (input as HTMLInputElement).value);

describe('CreateBoardPage', () => {
  it('is reachable from the home page switch', async () => {
    const user = userEvent.setup();
    renderAt('/');
    const nav = screen.getByRole('navigation', { name: 'What to create' });
    expect(within(nav).getByRole('link', { name: 'Poll' })).toHaveAttribute('aria-current', 'page');
    await user.click(within(nav).getByRole('link', { name: 'Retro board' }));
    expect(screen.getByRole('heading', { name: 'Create a retro board' })).toBeInTheDocument();
  });

  it('creates a board with the defaults and shows both links once', async () => {
    const api = mockApi({ 'POST /api/boards': { status: 201, body: created } });
    const user = userEvent.setup();
    renderAt('/b/new');

    expect(columnNames()).toEqual(['Keep', 'Change', 'Try Next Time', 'Needs']);
    await user.type(screen.getByLabelText('Title'), '  Dec 13 Softball Clinic  ');
    await user.click(screen.getByRole('button', { name: 'Create board' }));

    expect(await screen.findByText('Your board is live')).toBeInTheDocument();
    expect(api.requests[0]!.body).toEqual({
      title: 'Dec 13 Softball Clinic',
      note: '',
      columns: ['Keep', 'Change', 'Try Next Time', 'Needs'],
      allow_anonymous: true,
      votes_per_participant: 5,
      expires_in_days: 14,
    });
    expect(screen.getByLabelText('Share link')).toHaveValue(created.share_url);
    expect(screen.getByLabelText('Admin link')).toHaveValue(created.admin_url);
    expect(screen.getByRole('note')).toHaveTextContent(/Save your admin link now/);
  });

  it('edits, reorders, adds and removes columns', async () => {
    const api = mockApi({ 'POST /api/boards': { status: 201, body: created } });
    const user = userEvent.setup();
    renderAt('/b/new');
    await user.type(screen.getByLabelText('Title'), 'Retro');

    await user.click(screen.getByRole('button', { name: 'Remove column 4' }));
    await user.click(screen.getByRole('button', { name: 'Move column 3 up' }));
    await user.clear(screen.getByLabelText('Column 1'));
    await user.type(screen.getByLabelText('Column 1'), 'Went well');
    await user.click(screen.getByRole('button', { name: '+ Add column' }));
    await user.type(screen.getByLabelText('Column 4'), 'Questions');
    expect(columnNames()).toEqual(['Went well', 'Try Next Time', 'Change', 'Questions']);

    await user.type(screen.getByLabelText(/Note for participants/), 'Be kind.');
    await user.click(screen.getByLabelText(/Allow anonymous/));
    await user.clear(screen.getByLabelText('Votes per person'));
    await user.type(screen.getByLabelText('Votes per person'), '3');
    await user.click(screen.getByLabelText('30 days'));
    await user.click(screen.getByRole('button', { name: 'Create board' }));

    await screen.findByText('Your board is live');
    expect(api.requests[0]!.body).toMatchObject({
      note: 'Be kind.',
      columns: ['Went well', 'Try Next Time', 'Change', 'Questions'],
      allow_anonymous: false,
      votes_per_participant: 3,
      expires_in_days: 30,
    });
  });

  it('keeps between 2 and 6 columns', async () => {
    const user = userEvent.setup();
    renderAt('/b/new');
    await user.click(screen.getByRole('button', { name: 'Remove column 4' }));
    await user.click(screen.getByRole('button', { name: 'Remove column 3' }));
    expect(screen.getByRole('button', { name: 'Remove column 1' })).toBeDisabled();
    for (let i = 0; i < 4; i++) await user.click(screen.getByRole('button', { name: '+ Add column' }));
    expect(columnNames()).toHaveLength(6);
    expect(screen.queryByRole('button', { name: '+ Add column' })).not.toBeInTheDocument();
  });

  it('validates before calling the API', async () => {
    const api = mockApi({});
    const user = userEvent.setup();
    renderAt('/b/new');
    await user.click(screen.getByRole('button', { name: 'Create board' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a title.');

    await user.type(screen.getByLabelText('Title'), 'Retro');
    await user.clear(screen.getByLabelText('Column 2'));
    await user.type(screen.getByLabelText('Column 2'), 'keep');
    await user.click(screen.getByRole('button', { name: 'Create board' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Each column needs a different name.');

    await user.clear(screen.getByLabelText('Column 2'));
    await user.type(screen.getByLabelText('Column 2'), 'Change');
    await user.clear(screen.getByLabelText('Votes per person'));
    await user.type(screen.getByLabelText('Votes per person'), '11');
    await user.click(screen.getByRole('button', { name: 'Create board' }));
    expect(screen.getByRole('alert')).toHaveTextContent('1 to 10');
    expect(api).not.toHaveBeenCalled();
  });

  it('shows server errors', async () => {
    mockApi({ 'POST /api/boards': apiError(503, 'busy', 'Flashpoll is busy right now.') });
    const user = userEvent.setup();
    renderAt('/b/new');
    await user.type(screen.getByLabelText('Title'), 'Retro');
    await user.click(screen.getByRole('button', { name: 'Create board' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Flashpoll is busy right now.');
  });
});
