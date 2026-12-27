import { createMockMiddleware, type MockMiddleware, type MockMiddlewareOptions } from './service'

export interface MockMiddlewareStack {
  use(middleware: MockMiddleware): unknown
}

export function installMockMiddleware(
  middlewares: MockMiddlewareStack,
  options?: MockMiddlewareOptions,
): void {
  middlewares.use(createMockMiddleware(options))
}
