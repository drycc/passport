// @vitest-environment node

import { once } from 'node:events'
import { createServer, type Server } from 'node:http'
import type { AddressInfo } from 'node:net'
import { afterEach, describe, expect, it } from 'vitest'

import { createMockMiddleware } from '../../../../mock/service'
import { createMockState, type MockState } from '../../../../mock/state'

interface RunningMock {
  baseUrl: string
  state: MockState
}

const servers: Server[] = []

afterEach(async () => {
  await Promise.all(servers.splice(0).map(async (server) => {
    server.closeAllConnections()
    const closed = once(server, 'close')
    server.close()
    await closed
  }))
})

async function startMock(state = createMockState()): Promise<RunningMock> {
  const middleware = createMockMiddleware({ state })
  const server = createServer((request, response) => {
    void middleware(request, response, () => {
      response.statusCode = 418
      response.end('next')
    }).catch((error: unknown) => {
      response.statusCode = 500
      response.end(error instanceof Error ? error.message : 'unexpected test server error')
    })
  })
  servers.push(server)
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const address = server.address() as AddressInfo
  return { baseUrl: `http://127.0.0.1:${address.port}`, state }
}

async function json(response: Response): Promise<any> {
  return await response.json()
}

describe('Passport Mock Service', () => {
  it('serves settings, user, providers, identities, and tokens with real response shapes', async () => {
    const { baseUrl } = await startMock()

    const settings = await json(await fetch(`${baseUrl}/settings/`))
    expect(settings).toMatchObject({
      legal: false,
      dashboard_url: '/',
      registration_enabled: false,
    })

    const user = await json(await fetch(`${baseUrl}/user/info/`))
    expect(user).toMatchObject({
      username: 'mock-user',
      email: 'mock-user@example.test',
      first_name: 'Mock',
      last_name: 'User',
    })

    const providers = await json(await fetch(`${baseUrl}/user/identity-providers/`))
    expect(providers.count).toBeGreaterThan(0)
    expect(providers.results[0]).toHaveProperty('login_url')

    const identities = await json(await fetch(`${baseUrl}/user/identities/`))
    expect(identities.results[0]).toMatchObject({
      provider: 'github',
      email: 'mock-user@example.test',
    })

    const tokens = await json(await fetch(`${baseUrl}/user/tokens/`))
    expect(tokens.count).toBe(2)
    expect(tokens.results[0]).toHaveProperty('application')
  })

  it('filters, paginates, reads, and marks messages read in memory', async () => {
    const { baseUrl } = await startMock()

    const all = await json(await fetch(`${baseUrl}/user/messages/`))
    expect(all.count).toBe(8)

    const security = await json(await fetch(`${baseUrl}/user/messages/?category=security`))
    expect(security.results).toHaveLength(1)
    expect(security.results[0].title).toContain('sign-in')

    const unread = await json(await fetch(`${baseUrl}/user/messages/?is_read=false`))
    expect(unread.count).toBe(3)

    const searched = await json(await fetch(`${baseUrl}/user/messages/?search=quota`))
    expect(searched.count).toBe(1)

    const page = await json(await fetch(`${baseUrl}/user/messages/?limit=2&offset=2`))
    expect(page.count).toBe(8)
    expect(page.results).toHaveLength(2)
    expect(page.previous).toContain('offset=0')
    expect(page.next).toContain('offset=4')

    const detail = await json(await fetch(`${baseUrl}/user/messages/msg-3/`))
    expect(detail).toMatchObject({ id: 'msg-3', is_read: true })
    expect(detail.full_content).toContain('CPU quota')

    const afterDetail = await json(await fetch(`${baseUrl}/user/messages/?is_read=false`))
    expect(afterDetail.count).toBe(2)

    const markAll = await fetch(`${baseUrl}/user/messages/mark-all-read/`, { method: 'PUT' })
    expect(markAll.status).toBe(204)
    const afterMarkAll = await json(await fetch(`${baseUrl}/user/messages/?is_read=false`))
    expect(afterMarkAll.count).toBe(0)
  })

  it('persists profile, password, preferences, token, and identity mutations', async () => {
    const { baseUrl, state } = await startMock()

    const profile = await fetch(`${baseUrl}/user/info/`, {
      method: 'PUT',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ email: 'renamed@example.test', first_name: 'Renamed' }),
    })
    expect(profile.status).toBe(204)
    const updatedUser = await json(await fetch(`${baseUrl}/user/info/`))
    expect(updatedUser.email).toBe('renamed@example.test')
    expect(updatedUser.first_name).toBe('Renamed')

    const badPassword = await fetch(`${baseUrl}/user/password/`, {
      method: 'PUT',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ password: 'current', new_password: 'short' }),
    })
    expect(badPassword.status).toBe(400)
    const goodPassword = await fetch(`${baseUrl}/user/password/`, {
      method: 'PUT',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ password: 'current', new_password: 'long-enough-password' }),
    })
    expect(goodPassword.status).toBe(204)

    const preferences = await json(await fetch(`${baseUrl}/user/message-preferences/`))
    expect(preferences).toMatchObject({ email_alerts: true, notify_product: true })
    const savedPreferences = await json(await fetch(`${baseUrl}/user/message-preferences/`, {
      method: 'PUT',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        email_alerts: false,
        push_alerts: true,
        webhook_url: 'https://hooks.example.test/mock',
        notify_security: true,
        notify_system: false,
        notify_product: true,
        notify_alert: true,
        notify_service: false,
      }),
    }))
    expect(savedPreferences).toMatchObject({
      email_alerts: false,
      push_alerts: true,
      webhook_url: 'https://hooks.example.test/mock',
      notify_service: false,
    })

    expect(state.tokens).toHaveLength(2)
    const deleteToken = await fetch(`${baseUrl}/user/tokens/101/`, { method: 'DELETE' })
    expect(deleteToken.status).toBe(204)
    expect((await json(await fetch(`${baseUrl}/user/tokens/`))).count).toBe(1)
    expect((await fetch(`${baseUrl}/user/tokens/101/`, { method: 'DELETE' })).status).toBe(404)

    expect(state.identities).toHaveLength(1)
    const unlink = await fetch(`${baseUrl}/user/identities/301/`, { method: 'DELETE' })
    expect(unlink.status).toBe(204)
    expect((await json(await fetch(`${baseUrl}/user/identities/`))).count).toBe(0)
  })

  it('returns JSON errors for unknown API routes and keeps non-API routes on next', async () => {
    const { baseUrl } = await startMock()

    const unknown = await fetch(`${baseUrl}/user/unknown/`)
    expect(unknown.status).toBe(404)
    expect(await json(unknown)).toEqual({ detail: 'Not found.' })

    const nonApi = await fetch(`${baseUrl}/messages`)
    expect(nonApi.status).toBe(418)
    expect(await nonApi.text()).toBe('next')

    const logout = await fetch(`${baseUrl}/user/logout/`, { method: 'POST' })
    expect(logout.status).toBe(200)
  })
})
