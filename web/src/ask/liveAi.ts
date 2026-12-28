import type { AiConnect } from '@tensorpass/aiconnect'

/** The connections to an AI account that this page holds. */
const live = new Set<AiConnect>()

export function held(client: AiConnect): AiConnect {
  live.add(client)
  return client
}

export const letGo = (client: AiConnect) => live.delete(client)

// Where AI Connect 0.1.28 keeps an account someone signed in to on the page,
// and in the tab what a chat said, with the `visitor` it was said by. A question
// typed but not yet sent waits there too, while someone installs the wallet or
// goes to the TensorPass app; the way back from that app is kept for the site.
const ACCOUNT = 'aiconnect:web-account'
const SAID = /^(aiconnect(:chat:|:task:|-draft$)|tensorpass\.localConnection\.draft$)/
const HANDED = 'tensorpass.localConnection.handed'

function stored<T>(read: () => T): T | null {
  try {
    return read()
  } catch {
    return null // storage is blocked, or it isn't what we expect
  }
}

/** Drops what the tab keeps of the chats: all of it, or what others said. */
function forgetSaid(isTheirs: (said: string) => boolean): void {
  stored(() => {
    for (const [key, said] of Object.entries(sessionStorage) as [string, string][]) {
      if (SAID.test(key) && isTheirs(said)) sessionStorage.removeItem(key)
    }
  })
}

const saidBy = (said: string) => stored(() => (JSON.parse(said) as { visitor?: string }).visitor)

/** A tab the browser opened again may still hold what someone else said. AI
 *  Connect never shows it, but it would stay there until a chat opens. */
export function forgetOthers(id: string | undefined): void {
  if (id === sweep.id) sweep.timers.forEach(clearTimeout) // the same person is back
  forgetSaid((said) => Boolean(saidBy(said)) && saidBy(said) !== id)
}

// An answer cut short by the sign-out is kept once more as it stops, a moment
// after its chat has gone: looked for again after these, in ms.
const LATE = [0, 200, 2000]
let sweep: { id?: string; timers: number[] } = { timers: [] }

/**
 * Whoever was signed in has left: their AI account and what was said go too,
 * or the next person here would ask with that account. AI Connect ends the
 * account's sign-in with its service, so its own sign-out is used.
 */
export async function leaveAi(id: string): Promise<void> {
  forgetSaid(() => true)
  stored(() => localStorage.removeItem(HANDED))
  const timers = LATE.map((wait) => window.setTimeout(() => forgetSaid((said) => saidBy(said) === id), wait))
  sweep = { id, timers }
  await Promise.allSettled([...live].map((client) => client.disconnect()))
  if (stored(() => localStorage.getItem(ACCOUNT))) {
    const { trackerAi } = await import('./trackerChat')
    await trackerAi().signOut()
  }
}
