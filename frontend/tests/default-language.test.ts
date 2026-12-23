import { beforeEach, describe, expect, it, vi } from 'vitest'
import requestConfig from '@/i18n/request'

const request = vi.hoisted(() => ({ cookie: undefined as string | undefined }))

vi.mock('next-intl/server', () => ({ getRequestConfig: (config: unknown) => config }))
vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => (request.cookie ? { value: request.cookie } : undefined) }),
  headers: async () => new Headers({ 'accept-language': 'de-DE,de;q=0.9' }),
}))

const locale = async () => (await (requestConfig as () => Promise<{ locale: string }>)()).locale

describe('the language of the app', () => {
  beforeEach(() => {
    request.cookie = undefined
  })

  it('is English in a German browser until another one is picked', async () => {
    expect(await locale()).toBe('en')
  })

  it('is the one the user picked', async () => {
    request.cookie = 'de'
    expect(await locale()).toBe('de')
  })

  it('is English when the stored choice is not a language we have', async () => {
    request.cookie = 'xx'
    expect(await locale()).toBe('en')
  })
})
