/** Leave for an address the server built. Only web addresses, never javascript: or data:. */
export function leaveTo(url: string) {
  let target: URL
  try {
    target = new URL(url)
  } catch {
    return
  }
  if (target.protocol === 'https:' || target.protocol === 'http:') window.location.assign(url)
}
