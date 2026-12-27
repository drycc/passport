import type { IncomingMessage, ServerResponse } from 'node:http'

import { createMockState, type MockMessage, type MockState } from './state'

export interface MockMiddlewareOptions {
  state?: MockState
}

export type MockNext = (error?: unknown) => void

export type MockMiddleware = (
  request: IncomingMessage,
  response: ServerResponse,
  next: MockNext,
) => Promise<void>

class MockHttpError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message)
    this.name = 'MockHttpError'
  }
}

function absoluteRequestUrl(request: IncomingMessage): URL {
  const host = request.headers.host || 'localhost'
  return new URL(request.url || '/', `http://${host}`)
}

async function readJson(request: IncomingMessage): Promise<Record<string, unknown>> {
  const chunks: Buffer[] = []
  for await (const chunk of request) {
    chunks.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk))
  }
  const raw = Buffer.concat(chunks).toString('utf8')
  if (!raw) return {}
  try {
    const parsed = JSON.parse(raw) as unknown
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new MockHttpError(400, 'Malformed JSON.')
    }
    return parsed as Record<string, unknown>
  } catch (error) {
    if (error instanceof MockHttpError) throw error
    throw new MockHttpError(400, 'Malformed JSON.')
  }
}

function sendJson(response: ServerResponse, status: number, body: unknown): void {
  response.statusCode = status
  response.setHeader('content-type', 'application/json; charset=utf-8')
  response.end(JSON.stringify(body))
}

function sendNoContent(response: ServerResponse): void {
  response.statusCode = 204
  response.end()
}

function sendError(response: ServerResponse, status: number, detail: string): void {
  sendJson(response, status, { detail })
}

function paginate<T>(
  rows: T[],
  requestUrl: URL,
  defaultLimit: number,
): { count: number; next: string | null; previous: string | null; results: T[] } {
  const rawLimit = Number.parseInt(requestUrl.searchParams.get('limit') || '', 10)
  const rawOffset = Number.parseInt(requestUrl.searchParams.get('offset') || '', 10)
  const limit = Number.isFinite(rawLimit) && rawLimit > 0 ? rawLimit : defaultLimit
  const offset = Number.isFinite(rawOffset) && rawOffset >= 0 ? rawOffset : 0
  const results = rows.slice(offset, offset + limit)
  const makeUrl = (nextOffset: number) => {
    const url = new URL(requestUrl)
    url.searchParams.set('limit', String(limit))
    url.searchParams.set('offset', String(nextOffset))
    return url.toString()
  }
  return {
    count: rows.length,
    next: offset + results.length < rows.length && results.length > 0
      ? makeUrl(offset + limit)
      : null,
    previous: offset > 0 ? makeUrl(Math.max(offset - limit, 0)) : null,
    results,
  }
}

function preferenceUpdate(state: MockState, data: Record<string, unknown>): void {
  for (const key of Object.keys(state.preferences) as Array<keyof MockState['preferences']>) {
    if (key in data) {
      const value = data[key]
      if (key === 'webhook_url') {
        if (typeof value !== 'string') {
          throw new MockHttpError(400, 'webhook_url: Not a valid string.')
        }
        state.preferences.webhook_url = value
      } else {
        if (typeof value !== 'boolean') {
          throw new MockHttpError(400, `${key}: Must be a valid boolean.`)
        }
        state.preferences[key] = value
      }
    }
  }
}

function filteredMessages(state: MockState, requestUrl: URL): MockMessage[] {
  let rows = state.messages
  const category = requestUrl.searchParams.get('category')
  if (category && category !== 'all') {
    rows = rows.filter((message) => message.category === category)
  }
  const isRead = requestUrl.searchParams.get('is_read')
  if (isRead !== null) {
    const expected = !['false', '0', 'no'].includes(isRead.toLowerCase())
    rows = rows.filter((message) => message.is_read === expected)
  }
  const search = requestUrl.searchParams.get('search')
  if (search) {
    const needle = search.toLowerCase()
    rows = rows.filter((message) =>
      message.title.toLowerCase().includes(needle)
      || message.content.toLowerCase().includes(needle))
  }
  return rows
}

export function createMockMiddleware(options: MockMiddlewareOptions = {}): MockMiddleware {
  const state = options.state ?? createMockState()

  return async (request, response, next) => {
    try {
      const requestUrl = absoluteRequestUrl(request)
      const pathname = requestUrl.pathname.replace(/\/+$/, '') || '/'
      const method = (request.method || 'GET').toUpperCase()

      if (pathname.startsWith('/__mock__/')) {
        if (method === 'GET' && pathname.startsWith('/__mock__/oauth/')) {
          response.statusCode = 302
          response.setHeader('location', '/account-setting')
          response.end()
          return
        }
        sendError(response, 404, 'Not found.')
        return
      }

      const isApiRoute = pathname === '/settings'
        || pathname.startsWith('/settings/')
        || pathname === '/user'
        || pathname.startsWith('/user/')
      if (!isApiRoute) {
        next()
        return
      }

      if (method === 'GET' && pathname === '/settings') {
        sendJson(response, 200, {
          legal: false,
          dashboard_url: '/',
          contact_support_url: 'https://github.com/orgs/drycc/discussions',
          registration_enabled: false,
        })
        return
      }

      if (pathname === '/user/info') {
        if (method === 'GET') {
          sendJson(response, 200, state.user)
          return
        }
        if (method === 'PUT' || method === 'PATCH') {
          const data = await readJson(request)
          for (const field of ['email', 'first_name', 'last_name'] as const) {
            if (field in data) {
              if (typeof data[field] !== 'string') {
                throw new MockHttpError(400, `${field}: Not a valid string.`)
              }
              state.user[field] = data[field] as string
            }
          }
          sendNoContent(response)
          return
        }
      }

      if (pathname === '/user/csrf' && method === 'GET') {
        sendJson(response, 200, { csrf_token: 'mock-csrf-token' })
        return
      }

      if (pathname === '/user/logout' && method === 'POST') {
        sendJson(response, 200, { detail: 'Logged out.' })
        return
      }

      if (pathname === '/user/password' && method === 'PUT') {
        const data = await readJson(request)
        if (!data.password) throw new MockHttpError(400, 'password is a required field')
        if (!data.new_password) throw new MockHttpError(400, 'new_password is a required field')
        if (typeof data.new_password !== 'string' || data.new_password.length < 8) {
          throw new MockHttpError(400, 'password must be 8 or more characters.')
        }
        sendNoContent(response)
        return
      }

      if (pathname === '/user/tokens' && method === 'GET') {
        sendJson(response, 200, {
          count: state.tokens.length,
          next: null,
          previous: null,
          results: state.tokens,
        })
        return
      }
      const tokenMatch = /^\/user\/tokens\/([^/]+)$/.exec(pathname)
      if (tokenMatch && method === 'DELETE') {
        const index = state.tokens.findIndex((token) => String(token.id) === tokenMatch[1])
        if (index < 0) throw new MockHttpError(404, 'Not found.')
        state.tokens.splice(index, 1)
        sendNoContent(response)
        return
      }

      if (pathname === '/user/identity-providers' && method === 'GET') {
        sendJson(response, 200, { count: state.providers.length, results: state.providers })
        return
      }

      if (pathname === '/user/identities' && method === 'GET') {
        sendJson(response, 200, { count: state.identities.length, results: state.identities })
        return
      }
      const identityMatch = /^\/user\/identities\/([^/]+)$/.exec(pathname)
      if (identityMatch && method === 'DELETE') {
        const index = state.identities.findIndex((identity) => String(identity.id) === identityMatch[1])
        if (index < 0) throw new MockHttpError(404, 'Not found.')
        state.identities.splice(index, 1)
        sendNoContent(response)
        return
      }

      if (pathname === '/user/oauth/pending' && method === 'GET') {
        sendError(response, 404, 'No pending OAuth request')
        return
      }
      if (pathname === '/user/oauth/create' && method === 'POST') {
        sendError(response, 400, 'OAuth account creation is not available in the Mock Service.')
        return
      }

      if (pathname === '/user/messages' && method === 'GET') {
        const rows = filteredMessages(state, requestUrl)
        sendJson(response, 200, paginate(rows, requestUrl, 30))
        return
      }
      if (pathname === '/user/messages/mark-all-read' && method === 'PUT') {
        state.messages.forEach((message) => { message.is_read = true })
        sendNoContent(response)
        return
      }
      const messageMatch = /^\/user\/messages\/([^/]+)$/.exec(pathname)
      if (messageMatch && method === 'GET') {
        const message = state.messages.find((item) => item.id === messageMatch[1])
        if (!message) throw new MockHttpError(404, 'Not found.')
        message.is_read = true
        sendJson(response, 200, message)
        return
      }

      if (pathname === '/user/message-preferences') {
        if (method === 'GET') {
          sendJson(response, 200, state.preferences)
          return
        }
        if (method === 'PUT' || method === 'PATCH') {
          const data = await readJson(request)
          preferenceUpdate(state, data)
          sendJson(response, 200, state.preferences)
          return
        }
      }

      sendError(response, 404, 'Not found.')
    } catch (error) {
      if (error instanceof MockHttpError) {
        sendError(response, error.status, error.message)
      } else {
        sendError(response, 500, 'Internal mock error.')
      }
    }
  }
}
