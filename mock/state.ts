export interface MockMessage {
  id: string
  category: 'system' | 'product' | 'security' | 'alert' | 'service'
  title: string
  content: string
  full_content: string
  severity: 'info' | 'warning' | 'error' | 'success'
  is_read: boolean
  action_link: string
  action_text: string
  date: string
}

export interface MockPreference {
  email_alerts: boolean
  push_alerts: boolean
  webhook_url: string
  notify_security: boolean
  notify_system: boolean
  notify_product: boolean
  notify_alert: boolean
  notify_service: boolean
}

export interface MockState {
  user: {
    id: number
    username: string
    email: string
    first_name: string
    last_name: string
    is_staff: boolean
    is_active: boolean
    is_superuser: boolean
  }
  tokens: Array<{
    id: number
    application: string
    expires: string
    scope: string
    created: string
    updated: string
  }>
  identities: Array<{
    id: number
    provider: string
    display_name: string
    uid: string
    icon: string
    email: string
  }>
  providers: Array<{ name: string; icon: string; login_url: string }>
  messages: MockMessage[]
  preferences: MockPreference
}

export function createMockState(): MockState {
  return {
    user: {
      id: 1,
      username: 'mock-user',
      email: 'mock-user@example.test',
      first_name: 'Mock',
      last_name: 'User',
      is_staff: false,
      is_active: true,
      is_superuser: false,
    },
    tokens: [
      {
        id: 101,
        application: 'Drycc CLI',
        expires: '2027-01-15T12:00:00Z',
        scope: 'openid profile email',
        created: '2026-12-01T09:00:00Z',
        updated: '2026-12-01T09:00:00Z',
      },
      {
        id: 102,
        application: 'CI Deploy',
        expires: '2027-03-04T05:06:07Z',
        scope: 'openid profile',
        created: '2026-12-10T03:04:05Z',
        updated: '2026-12-11T04:05:06Z',
      },
    ],
    identities: [
      {
        id: 301,
        provider: 'github',
        display_name: 'Github',
        uid: 'mock-github-1',
        icon: '',
        email: 'mock-user@example.test',
      },
    ],
    providers: [
      {
        name: 'github',
        icon: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 0a8 8 0 0 0-2.5 15.6c.4.1.6-.2.6-.4v-1.4c-2.2.5-2.7-.9-2.7-.9-.3-.9-.8-1.2-.8-1.2-.7-.5.1-.5.1-.5.8.1 1.2.8 1.2.8.7 1.2 1.9.9 2.3.7.1-.5.3-.9.5-1.1-1.8-.2-3.7-.9-3.7-3.9 0-.9.3-1.6.8-2.1-.1-.2-.4-1 .1-2.1 0 0 .7-.2 2.2.8a7.7 7.7 0 0 1 4 0c1.5-1 2.2-.8 2.2-.8.5 1.1.2 1.9.1 2.1.5.5.8 1.2.8 2.1 0 3-1.9 3.7-3.7 3.9.3.3.6.8.6 1.6v2.4c0 .2.2.5.6.4A8 8 0 0 0 8 0z"/></svg>',
        login_url: '/__mock__/oauth/github',
      },
    ],
    messages: [
      {
        id: 'msg-1',
        category: 'system',
        title: 'Welcome to the Drycc Passport Mock Service',
        content: 'This local preview is served with deterministic fixtures and in-memory state.',
        full_content:
          'This local preview is served with deterministic fixtures and in-memory state.\n\nUse it to review <b>account, token, and message</b> screens without running Django, PostgreSQL, or Valkey.\n\n- Mutations update this in-memory state until the server restarts.\n- OAuth sign-in and Django login/authorize pages are not mocked.',
        severity: 'info',
        is_read: false,
        action_link: '',
        action_text: '',
        date: 'Dec 26, 2026, 09:30',
      },
      {
        id: 'msg-2',
        category: 'security',
        title: 'New sign-in from Chrome on Linux',
        content: 'A new session authenticated successfully for your account.',
        full_content:
          'A new session authenticated successfully for your account.\n\nIf this was not you, review your <code>Access Tokens</code> and change your password immediately.',
        severity: 'warning',
        is_read: false,
        action_link: '/access-tokens',
        action_text: 'Review access tokens',
        date: 'Dec 25, 2026, 18:10',
      },
      {
        id: 'msg-3',
        category: 'alert',
        title: 'Workspace quota approaching limit',
        content: 'The production workspace is using 85% of its configured CPU quota.',
        full_content:
          'The production workspace is using 85% of its configured CPU quota.\n\nReview workload usage before the next deployment wave.',
        severity: 'error',
        is_read: false,
        action_link: '/',
        action_text: 'Open overview',
        date: 'Dec 24, 2026, 14:05',
      },
      {
        id: 'msg-4',
        category: 'product',
        title: 'Dark console preview is now available',
        content: 'The website design system has been applied to Passport and Dashboard.',
        full_content:
          'The website design system has been applied to Passport and Dashboard.\n\nThe <b>Drycc</b> dark token system, self-hosted fonts, and updated mark are included in this branch.',
        severity: 'info',
        is_read: true,
        action_link: '',
        action_text: '',
        date: 'Dec 23, 2026, 11:45',
      },
      {
        id: 'msg-5',
        category: 'service',
        title: 'Scheduled maintenance completed',
        content: 'The identity service maintenance window completed without incident.',
        full_content:
          'The identity service maintenance window completed without incident.\n\nAll authentication, token, and message endpoints are operating normally.',
        severity: 'success',
        is_read: true,
        action_link: '',
        action_text: '',
        date: 'Dec 22, 2026, 06:20',
      },
      {
        id: 'msg-6',
        category: 'system',
        title: 'Account email confirmation notice',
        content: 'Email changes require confirmation when SMTP is configured.',
        full_content:
          'Email changes require confirmation when SMTP is configured.\n\nIn the Mock Service, profile updates succeed immediately.',
        severity: 'info',
        is_read: true,
        action_link: '/account-setting',
        action_text: 'Open account settings',
        date: 'Dec 21, 2026, 16:00',
      },
      {
        id: 'msg-7',
        category: 'product',
        title: 'Passport API scopes refreshed',
        content: 'OpenID profile scopes are available for new access tokens.',
        full_content:
          'OpenID profile scopes are available for new access tokens.\n\nExisting tokens keep their current scopes until they expire.',
        severity: 'info',
        is_read: true,
        action_link: '',
        action_text: '',
        date: 'Dec 20, 2026, 10:15',
      },
      {
        id: 'msg-8',
        category: 'service',
        title: 'Webhook delivery retries enabled',
        content: 'Failed webhook deliveries are retried with exponential backoff.',
        full_content:
          'Failed webhook deliveries are retried with exponential backoff.\n\nConfigure a payload URL in Message Preferences to preview the webhook form.',
        severity: 'info',
        is_read: true,
        action_link: '/messages/preferences',
        action_text: 'Open preferences',
        date: 'Dec 19, 2026, 08:40',
      },
    ],
    preferences: {
      email_alerts: true,
      push_alerts: false,
      webhook_url: '',
      notify_security: true,
      notify_system: true,
      notify_product: true,
      notify_alert: true,
      notify_service: true,
    },
  }
}
