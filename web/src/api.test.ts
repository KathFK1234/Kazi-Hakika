import { vi } from 'vitest'
import { ApiError, request } from './api'

function respond(body: string, status: number, type = 'text/html') {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body, { status, headers: { 'Content-Type': type } })))
}

describe('request', () => {
  it.each(['Failed to fetch', 'Load failed', 'NetworkError when attempting to fetch resource.'])(
    'says plainly that nothing answered, not %j',
    async (words) => {
      vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError(words)))
      const error = await request('POST', '/api/x', {}).catch((e: unknown) => e)
      // Not an ApiError: the server has said nothing.
      expect(error).not.toBeInstanceOf(ApiError)
      expect((error as Error).message).toBe("The server didn't answer. Check your connection, then try again.")
    },
  )

  it('turns an HTML success body into a friendly ApiError', async () => {
    respond('<html>waking up</html>', 200)
    await expect(request('GET', '/api/x')).rejects.toThrow('unexpected reply')
  })

  it('turns an HTML error page into a friendly ApiError', async () => {
    respond('<html>502</html>', 502)
    const error = await request('GET', '/api/x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).status).toBe(502)
    expect((error as ApiError).message).toBe('Something went wrong. Please try again.')
  })

  it('shows the first validation message with its field', async () => {
    respond(JSON.stringify({ detail: [{ loc: ['body', 'role_title'], msg: 'String should have at least 1 character' }] }), 422, 'application/json')
    await expect(request('POST', '/api/x', {})).rejects.toMatchObject({
      message: 'Role title: please fill this in.',
      field: 'role_title',
      status: 422,
    })
  })

  it.each([
    ['String should have at least 20 characters', 'Email: please use at least 20 characters.'],
    ['String should have at most 200 characters', 'Email: please keep it to 200 characters or fewer.'],
    ['Field required', 'Email: please fill this in.'],
    ['value is not a valid email address: An email address must have an @-sign.', 'Email: please enter a full email address, like name@example.com.'],
    ['Input should be a valid integer', 'Email: Input should be a valid integer'],
  ])('puts the validator message %j in plain words', async (msg, shown) => {
    respond(JSON.stringify({ detail: [{ loc: ['body', 'email'], msg }] }), 422, 'application/json')
    await expect(request('POST', '/api/x', {})).rejects.toMatchObject({ message: shown, field: 'email' })
  })

  it('shows our own validation sentences as written, without the field key', async () => {
    respond(
      JSON.stringify({ detail: [{ loc: ['body', 'handle'], msg: 'Value error, Handle: 3 to 30 letters, numbers, - or _.' }] }),
      422,
      'application/json',
    )
    await expect(request('POST', '/api/x', {})).rejects.toMatchObject({
      message: 'Handle: 3 to 30 letters, numbers, - or _.',
      field: 'handle',
    })
  })
})
