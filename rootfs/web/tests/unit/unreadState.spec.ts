import { flushPromises, mount } from "@vue/test-utils";
import { createMemoryHistory, createRouter } from "vue-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { globalState, invalidateMessages } from "../../src/store";

const { getMessagesMock, getMessageDetailMock, getSettingsMock, markAllAsReadMock } =
  vi.hoisted(() => ({
    getMessagesMock: vi.fn(),
    getMessageDetailMock: vi.fn(),
    getSettingsMock: vi.fn(),
    markAllAsReadMock: vi.fn(),
  }));

vi.mock("../../src/services/messages", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    getMessages: getMessagesMock,
    getMessageDetail: getMessageDetailMock,
    markAllAsRead: markAllAsReadMock,
  };
});

vi.mock("../../src/services/settings", () => ({
  getSettings: getSettingsMock,
}));

type Message = {
  id: string;
  category: string;
  title: string;
  content: string;
  date: string;
  is_read: boolean;
  severity: string;
};

type MessageListResponse = {
  data: {
    count: number;
    next: string | null;
    previous: string | null;
    results: Message[];
  };
};

function message(id: string, isRead: boolean, title = `Message ${id}`): Message {
  return {
    id,
    category: "system",
    title,
    content: `${title} content`,
    date: "2026-12-02T12:00:00Z",
    is_read: isRead,
    severity: "info",
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((resolvePromise) => {
    resolve = resolvePromise;
  });
  return { promise, resolve };
}

function messageListResponse(
  count: number,
  results: Message[],
): MessageListResponse {
  return {
    data: {
      count,
      next: null,
      previous: null,
      results,
    },
  };
}

function messageDetailResponse(id: string) {
  return {
    data: {
      id,
      category: "system",
      title: `Message ${id}`,
      full_content: `Content for ${id}`,
      content: `Content for ${id}`,
      date: "2026-12-02T12:00:00Z",
      is_read: true,
      severity: "info",
      action_link: `/messages/${id}/action`,
      action_text: "Open message",
    },
  };
}

const wrappers: Array<ReturnType<typeof mount>> = [];
let serverUnreadCount = 0;
let serverUnreadMessages: Message[] = [];
let serverRecentCount = 0;
let serverRecentMessages: Message[] = [];

async function testRouter(path: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/", component: { template: "<div />" } },
      { path: "/messages", component: { template: "<div />" } },
      { path: "/messages/:id", component: { template: "<div />" } },
    ],
  });
  await router.push(path);
  await router.isReady();
  return router;
}

async function mountOverview() {
  const router = await testRouter("/");
  const { default: Overview } = await import("../../src/views/Overview.vue");
  const wrapper = mount(Overview, {
    global: {
      plugins: [router],
      stubs: {
        MainFooter: true,
        NavMenu: true,
        UserMenu: true,
      },
    },
  });
  wrappers.push(wrapper);
  await flushPromises();
  return wrapper;
}

async function mountNavBar() {
  const router = await testRouter("/");
  const { default: NavBar } = await import("../../src/components/NavBar.vue");
  const wrapper = mount(NavBar, {
    global: {
      plugins: [router],
      stubs: {
        NavMenu: true,
        UserMenu: true,
      },
    },
  });
  wrappers.push(wrapper);
  return wrapper;
}

async function mountMessageDetail() {
  const router = await testRouter("/messages/A");
  const { default: MessageDetail } = await import(
    "../../src/views/MessageDetail.vue"
  );
  const wrapper = mount(MessageDetail, {
    global: {
      plugins: [router],
      stubs: {
        MessageRightSidebar: true,
        MessageSidebar: true,
        NavBar: true,
      },
    },
  });
  wrappers.push(wrapper);
  await flushPromises();
  return wrapper;
}

function expectIndicators(wrapper: ReturnType<typeof mount>, visible: boolean) {
  expect(
    wrapper
      .find('button[aria-label="Notifications"] .animate-ping')
      .exists(),
  ).toBe(visible);
  expect(wrapper.find(".animate-pulse").exists()).toBe(visible);
}

function expectAuthoritativeRequests(fromCall = 0) {
  expect(getMessagesMock.mock.calls.slice(fromCall)).toEqual([
    ["all", 1, 0, false],
    ["all", 5, 0],
  ]);
}

describe("authoritative unread state", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    wrappers.length = 0;
    globalState.messagesVersion = 0;
    globalState.unreadCount = 0;
    globalState.settingsLoaded = true;
    serverUnreadCount = 0;
    serverUnreadMessages = [];
    serverRecentCount = 0;
    serverRecentMessages = [];

    getMessagesMock.mockImplementation(
      async (_category: string, limit: number) => {
        if (limit === 1) {
          return messageListResponse(serverUnreadCount, serverUnreadMessages);
        }
        return messageListResponse(serverRecentCount, serverRecentMessages);
      },
    );
    getMessageDetailMock.mockResolvedValue(messageDetailResponse("A"));
    getSettingsMock.mockResolvedValue({ data: {} });
    markAllAsReadMock.mockResolvedValue({ status: 204 });
  });

  afterEach(() => {
    wrappers.forEach((wrapper) => wrapper.unmount());
  });

  it("shows both indicators when the latest five are read but the sixth is unread", async () => {
    serverUnreadCount = 1;
    serverUnreadMessages = [message("6", false, "Sixth unread")];
    serverRecentCount = 6;
    serverRecentMessages = [1, 2, 3, 4, 5].map((id) =>
      message(String(id), true, `Recent ${id}`),
    );

    const wrapper = await mountOverview();

    expect(globalState.unreadCount).toBe(1);
    expectIndicators(wrapper, true);
    expectAuthoritativeRequests();
    expect(wrapper.findAll('a[href^="/messages/"]')).toHaveLength(5);
    [1, 2, 3, 4, 5].forEach((id) => {
      expect(wrapper.text()).toContain(`Recent ${id}`);
    });
    expect(wrapper.text()).not.toContain("Sixth unread");
  });

  it("hides both indicators when there are zero messages", async () => {
    const wrapper = await mountOverview();

    expect(globalState.unreadCount).toBe(0);
    expectIndicators(wrapper, false);
    expect(wrapper.text()).toContain("No messages");
    expectAuthoritativeRequests();
  });

  it("clears both indicators through the shared invalidation after mark-all-read", async () => {
    serverUnreadCount = 2;
    serverUnreadMessages = [message("1", false)];
    serverRecentCount = 2;
    serverRecentMessages = [message("1", false), message("2", false)];
    markAllAsReadMock.mockImplementation(async () => {
      serverUnreadCount = 0;
      serverUnreadMessages = [];
      serverRecentMessages = serverRecentMessages.map((item) => ({
        ...item,
        is_read: true,
      }));
      return { status: 204 };
    });
    const wrapper = await mountOverview();
    expectIndicators(wrapper, true);

    const markAllButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "Mark all read");
    expect(markAllButton).toBeDefined();
    await markAllButton!.trigger("click");
    await flushPromises();

    expect(markAllAsReadMock).toHaveBeenCalledTimes(1);
    expect(globalState.messagesVersion).toBe(1);
    expect(globalState.unreadCount).toBe(0);
    expectIndicators(wrapper, false);
    expectAuthoritativeRequests(2);
  });

  it("refreshes both indicators after message detail invalidates shared state", async () => {
    serverUnreadCount = 1;
    serverUnreadMessages = [message("A", false)];
    serverRecentCount = 1;
    serverRecentMessages = [message("A", false)];
    const wrapper = await mountOverview();
    expectIndicators(wrapper, true);
    getMessageDetailMock.mockImplementation(async () => {
      serverUnreadCount = 0;
      serverUnreadMessages = [];
      serverRecentMessages = serverRecentMessages.map((item) => ({
        ...item,
        is_read: true,
      }));
      return messageDetailResponse("A");
    });

    await mountMessageDetail();

    expect(globalState.messagesVersion).toBe(1);
    expect(globalState.unreadCount).toBe(0);
    expectIndicators(wrapper, false);
    expectAuthoritativeRequests(2);
  });

  it("ignores request A after request B replaces it without clearing B's loading state", async () => {
    const requestAUnread = deferred<MessageListResponse>();
    const requestARecent = deferred<MessageListResponse>();
    const requestBUnread = deferred<MessageListResponse>();
    const requestBRecent = deferred<MessageListResponse>();
    getMessagesMock
      .mockReturnValueOnce(requestAUnread.promise)
      .mockReturnValueOnce(requestARecent.promise)
      .mockReturnValueOnce(requestBUnread.promise)
      .mockReturnValueOnce(requestBRecent.promise);
    const wrapper = await mountNavBar();
    expectAuthoritativeRequests();
    invalidateMessages();
    await wrapper.vm.$nextTick();
    expectAuthoritativeRequests(2);

    requestAUnread.resolve(
      messageListResponse(9, [message("stale", false, "Stale unread")]),
    );
    requestARecent.resolve(
      messageListResponse(1, [message("stale", false, "Stale recent")]),
    );
    await flushPromises();

    expect(globalState.unreadCount).toBe(0);
    expect(wrapper.text()).not.toContain("Stale recent");
    expect(wrapper.text()).toContain("Loading...");

    requestBUnread.resolve(
      messageListResponse(2, [message("new", false, "New unread")]),
    );
    requestBRecent.resolve(
      messageListResponse(1, [message("new", false, "New recent")]),
    );
    await flushPromises();

    expect(globalState.unreadCount).toBe(2);
    expect(wrapper.text()).toContain("New recent");
    expect(wrapper.text()).not.toContain("Stale recent");
    expect(wrapper.text()).not.toContain("Loading...");
  });

  it("ignores fetch responses that arrive after unmount", async () => {
    const unreadRequest = deferred<MessageListResponse>();
    const recentRequest = deferred<MessageListResponse>();
    getMessagesMock
      .mockReturnValueOnce(unreadRequest.promise)
      .mockReturnValueOnce(recentRequest.promise);
    globalState.unreadCount = 4;
    const wrapper = await mountNavBar();
    expectAuthoritativeRequests();

    wrapper.unmount();
    unreadRequest.resolve(
      messageListResponse(9, [message("late", false, "Late unread")]),
    );
    recentRequest.resolve(
      messageListResponse(1, [message("late", false, "Late recent")]),
    );
    await flushPromises();

    expect(globalState.unreadCount).toBe(4);
  });
});
