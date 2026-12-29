import type { Answer } from "./discover";

export const EVERY = 5000;
const TRIES = 5; // failed asks in a row before we give up

/** null if it is not an answer. */
function parse(text: string): Answer | null {
  try {
    const answer = JSON.parse(text);
    return answer.places ? answer : null;
  } catch {
    return null;
  }
}

/**
 * Asks for news of a running search until it ends. Returns a function that stops asking.
 * `onGiveUp(true)`: the API does not know the search.
 */
export function poll(id: string, wait: number, onAnswer: (answer: Answer) => void, onGiveUp: (unknown: boolean) => void) {
  let timer: ReturnType<typeof setTimeout>;
  let failures = 0;
  let last = "";
  let busy = false;
  let over = false;

  function stop() {
    over = true;
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", visibility);
  }

  async function ask() {
    clearTimeout(timer);
    if (over || busy || document.hidden) return;
    busy = true;
    // The time limit: a request that hangs must not stop the asking
    const response = await fetch(`/api/discover/${id}`, { cache: "no-store", signal: AbortSignal.timeout(20_000) }).catch(() => null);
    const text = response?.ok ? await response.text().catch(() => "") : "";
    busy = false;
    if (over) return;
    const answer = text === last ? null : parse(text);
    if (text && text === last) failures = 0; // no news: nothing to draw or save
    else if (answer) {
      failures = 0;
      last = text;
      onAnswer(answer);
      if (answer.state !== "searching") return stop();
    } else if (response?.status === 404 || ++failures >= TRIES) {
      stop();
      return onGiveUp(response?.status === 404);
    }
    timer = setTimeout(ask, EVERY); // after the answer, so requests never overlap
  }

  function visibility() {
    if (document.hidden) clearTimeout(timer);
    else ask();
  }

  document.addEventListener("visibilitychange", visibility);
  timer = setTimeout(ask, wait);
  return stop;
}
