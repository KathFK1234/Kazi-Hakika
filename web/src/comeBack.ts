/** Where to go after signing in. Only the router sets this state, and only
 *  addresses inside the app count, so it can't be used to send people away. */
export function comeBackTo(state: unknown): string {
  const from = state && typeof state === 'object' && 'from' in state ? state.from : null
  return typeof from === 'string' && /^\/(?![/\\])/.test(from) ? from : '/'
}
