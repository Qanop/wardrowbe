import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { App, appOrigin } from '../../extension/app.js'
import { COLORS, PATTERNS, TYPES } from '../../extension/vocabulary.js'

const vocabulary = JSON.parse(
  readFileSync(resolve(__dirname, '../../backend/app/data/garment_vocabulary.json'), 'utf8'),
)
const values = (entries: { value: string }[]) => entries.map(({ value }) => value)

describe('the Chrome extension', () => {
  it('knows the same words as the app', () => {
    expect(TYPES).toEqual(values(vocabulary.types))
    expect(COLORS).toEqual(values(vocabulary.colors))
    expect(PATTERNS).toEqual(vocabulary.patterns)
  })

  it.each([
    ['wardrobe.example.com', 'https://wardrobe.example.com'],
    [' http://localhost:3000/dashboard ', 'http://localhost:3000'],
    ['', null],
    ['file:///etc/hosts', null],
    ['not an address', null],
  ])('takes %j as %j', (typed, origin) => expect(appOrigin(typed)).toBe(origin))

  const answers = (...list: [number, unknown][]) => {
    global.fetch = vi.fn(async () => {
      const [status, body] = list.shift()!
      return Response.json(body, { status })
    }) as unknown as typeof fetch
  }

  it('asks for a new session once when the old one ended', async () => {
    answers([200, { accessToken: 'a' }], [401, {}], [200, { accessToken: 'b' }], [200, { pictures: [] }])
    expect(await new App('https://w.test').pictures()).toEqual({ pictures: [] })
    expect(vi.mocked(global.fetch).mock.lastCall?.[1]?.headers).toMatchObject({ Authorization: 'Bearer b' })
  })

  it('says when nobody is signed in', async () => {
    answers([200, {}])
    await expect(new App('https://w.test').me()).rejects.toMatchObject({ code: 'SIGNED_OUT' })
  })
})
