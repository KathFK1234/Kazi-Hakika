// The site's tabs in one browser share one sign-in. This tells the others when
// someone signs out or in here, so none goes on showing the person before.

type Word = 'ended' | 'changed'

const channel = typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel('kazi-session')

export const tellTabs = (word: Word) => channel?.postMessage(word)

export function onTabWord(listen: (word: Word) => void): () => void {
  const heard = (event: MessageEvent<Word>) => listen(event.data)
  channel?.addEventListener('message', heard)
  return () => channel?.removeEventListener('message', heard)
}
