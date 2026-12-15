import { type KeyboardEvent, type ReactNode, useId, useRef, useState } from 'react';
import type { BoardCard, BoardColumn } from '../lib/types';
import { useMediaQuery } from '../lib/useMediaQuery';

export const WIDE_QUERY = '(min-width: 768px)';

/** Most votes first; ties (and hidden counts) keep posting order. */
export const byVotes = (cards: BoardCard[]) =>
  [...cards].sort((a, b) => (b.votes ?? 0) - (a.votes ?? 0));

interface BoardColumnsProps {
  columns: BoardColumn[];
  cards: BoardCard[];
  renderCard: (card: BoardCard) => ReactNode;
  /** Shown under each column's cards, e.g. the "add a card" form. */
  renderFooter?: (column: BoardColumn) => ReactNode;
}

/**
 * Columns side by side on wide screens. On phones, one column at a time behind tabs, so cards
 * stay readable instead of squeezed into a grid (docs/spec.md, 6.1).
 */
export default function BoardColumns({ columns, cards, renderCard, renderFooter }: BoardColumnsProps) {
  const wide = useMediaQuery(WIDE_QUERY);
  const [active, setActive] = useState(columns[0]?.id ?? '');
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  const id = useId();
  const cardsIn = (column: BoardColumn) => cards.filter((card) => card.column_id === column.id);

  const panel = (column: BoardColumn, props: object = {}) => {
    const columnCards = cardsIn(column);
    return (
      <section key={column.id} className="board-column" {...props}>
        {wide && (
          <h2 className="column-title">
            {column.name} <span className="count">{columnCards.length}</span>
          </h2>
        )}
        {columnCards.length === 0 && <p className="muted empty-column">No cards yet.</p>}
        <ul className="card-list">
          {columnCards.map((card) => (
            <li key={card.card_id}>{renderCard(card)}</li>
          ))}
        </ul>
        {renderFooter?.(column)}
      </section>
    );
  };

  if (wide) {
    return (
      <div className="board-grid" style={{ gridTemplateColumns: `repeat(${columns.length}, minmax(0, 1fr))` }}>
        {columns.map((column) => panel(column))}
      </div>
    );
  }

  // Arrow keys move between tabs (WAI-ARIA tabs pattern, automatic activation).
  const onKeyDown = (e: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const last = columns.length - 1;
    const target = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: last }[e.key];
    if (target === undefined) return;
    e.preventDefault();
    const next = (target + columns.length) % columns.length;
    setActive(columns[next]!.id);
    tabs.current[next]?.focus();
  };

  const current = columns.find((column) => column.id === active) ?? columns[0]!;
  return (
    <div className="board-tabs">
      <div role="tablist" aria-label="Columns" className="tablist">
        {columns.map((column, i) => {
          const selected = column.id === current.id;
          return (
            <button
              key={column.id}
              ref={(el) => {
                tabs.current[i] = el;
              }}
              type="button"
              role="tab"
              id={`${id}-tab-${column.id}`}
              aria-selected={selected}
              aria-controls={`${id}-panel`}
              tabIndex={selected ? 0 : -1}
              onClick={() => setActive(column.id)}
              onKeyDown={(e) => onKeyDown(e, i)}
            >
              {column.name} <span className="count">{cardsIn(column).length}</span>
            </button>
          );
        })}
      </div>
      {panel(current, {
        role: 'tabpanel',
        id: `${id}-panel`,
        'aria-labelledby': `${id}-tab-${current.id}`,
        tabIndex: 0,
      })}
    </div>
  );
}
