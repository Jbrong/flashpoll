// The optional name shown on a participant's retro board posts. It stays in this browser and
// is only sent with posts that aren't anonymous (docs/spec.md, 6.2).
const STORAGE_KEY = 'flashpoll.displayName';
export const MAX_NAME_LENGTH = 40;

export function getDisplayName(): string {
  try {
    return localStorage.getItem(STORAGE_KEY) ?? '';
  } catch {
    return '';
  }
}

export function setDisplayName(name: string): void {
  try {
    const trimmed = name.trim().slice(0, MAX_NAME_LENGTH);
    if (trimmed) localStorage.setItem(STORAGE_KEY, trimmed);
    else localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Storage blocked: the name lasts for this page only (kept in component state).
  }
}

const PROMPT_KEY = 'flashpoll.namePromptSeen';

/** Whether to ask for a name on arrival: only once, and only if there isn't one. */
export function shouldPromptForName(): boolean {
  try {
    return !getDisplayName() && localStorage.getItem(PROMPT_KEY) !== '1';
  } catch {
    return false;
  }
}

export function markNamePromptSeen(): void {
  try {
    localStorage.setItem(PROMPT_KEY, '1');
  } catch {
    // ignore
  }
}
