import { flushPromises, mount, RouterLinkStub } from "@vue/test-utils";
import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

import { globalState } from "../../src/store";

const { getMessagesMock, getSettingsMock, markAllAsReadMock } = vi.hoisted(
  () => ({
    getMessagesMock: vi.fn(),
    getSettingsMock: vi.fn(),
    markAllAsReadMock: vi.fn(),
  }),
);

vi.mock("../../src/services/messages", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    getMessages: getMessagesMock,
    markAllAsRead: markAllAsReadMock,
  };
});

vi.mock("../../src/services/settings", () => ({
  getSettings: getSettingsMock,
}));

vi.mock("vue-router", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    useRoute: () => ({ query: { category: "security" } }),
  };
});

type MessageResponse = {
  data: {
    count: number;
    next: string | null;
    previous: string | null;
    results: Array<{
      id: string;
      category: string;
      title: string;
      content: string;
      date: string;
      is_read: boolean;
      severity: string;
    }>;
  };
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

function messageResponse(title: string, count = 1): MessageResponse {
  return {
    data: {
      count,
      next: null,
      previous: null,
      results: [
        {
          id: `message-${title}`,
          category: "security",
          title,
          content: `${title} content`,
          date: "2026-12-02T12:00:00Z",
          is_read: false,
          severity: "warning",
        },
      ],
    },
  };
}

const wrappers: Array<ReturnType<typeof mount>> = [];

async function mountMessageList() {
  const { default: MessageList } = await import(
    "../../src/views/MessageList.vue"
  );
  const wrapper = mount(MessageList, {
    global: {
      stubs: {
        NavBar: true,
        MessageSidebar: true,
        RouterLink: RouterLinkStub,
      },
    },
  });
  wrappers.push(wrapper);
  return wrapper;
}

function getButton(wrapper: ReturnType<typeof mount>, text: string) {
  const button = wrapper
    .findAll("button")
    .find((candidate) => candidate.text() === text);
  if (!button) throw new Error(`${text} button not found`);
  return button;
}

describe("MessageList request state", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    wrappers.length = 0;
    globalState.messagesVersion = 0;
    globalState.settingsLoaded = true;
    getMessagesMock.mockResolvedValue(messageResponse("Initial"));
    getSettingsMock.mockResolvedValue({ data: {} });
    markAllAsReadMock.mockResolvedValue({ status: 204 });
  });

  afterEach(() => {
    wrappers.forEach((wrapper) => wrapper.unmount());
  });

  it("keeps the newest results when request B resolves before request A", async () => {
    const requestA = deferred<MessageResponse>();
    const requestB = deferred<MessageResponse>();
    getMessagesMock
      .mockReturnValueOnce(requestA.promise)
      .mockReturnValueOnce(requestB.promise);
    const wrapper = await mountMessageList();

    expect(getMessagesMock).toHaveBeenNthCalledWith(
      1,
      "security",
      30,
      0,
      undefined,
      undefined,
    );
    const search = wrapper.get('input[type="text"]');
    await search.setValue("latest");
    await search.trigger("keyup.enter");
    expect(getMessagesMock).toHaveBeenNthCalledWith(
      2,
      "security",
      30,
      0,
      undefined,
      "latest",
    );

    requestB.resolve(messageResponse("Newest"));
    await flushPromises();
    expect(wrapper.text()).toContain("Newest");
    expect(wrapper.text()).not.toContain("Loading...");

    requestA.resolve(messageResponse("Stale"));
    await flushPromises();
    expect(wrapper.text()).toContain("Newest");
    expect(wrapper.text()).not.toContain("Stale");
    expect(wrapper.text()).not.toContain("Loading...");
  });

  it("keeps loading when request A resolves while request B is pending", async () => {
    const requestA = deferred<MessageResponse>();
    const requestB = deferred<MessageResponse>();
    getMessagesMock
      .mockReturnValueOnce(requestA.promise)
      .mockReturnValueOnce(requestB.promise);
    const wrapper = await mountMessageList();

    const search = wrapper.get('input[type="text"]');
    await search.setValue("latest");
    await search.trigger("keyup.enter");
    requestA.resolve(messageResponse("Stale"));
    await flushPromises();

    expect(wrapper.text()).not.toContain("Stale");
    expect(wrapper.text()).toContain("Loading...");

    requestB.resolve(messageResponse("Newest"));
    await flushPromises();
    expect(wrapper.text()).toContain("Newest");
    expect(wrapper.text()).not.toContain("Loading...");
  });

  it("ignores repeated next clicks while the next page is loading", async () => {
    const nextRequest = deferred<MessageResponse>();
    getMessagesMock
      .mockResolvedValueOnce(messageResponse("First page", 100))
      .mockReturnValue(nextRequest.promise);
    const wrapper = await mountMessageList();
    await flushPromises();
    const nextButton = getButton(wrapper, "Next");
    const previousButton = getButton(wrapper, "Previous");

    await nextButton.trigger("click");
    expect([
      (previousButton.element as HTMLButtonElement).disabled,
      (nextButton.element as HTMLButtonElement).disabled,
    ]).toEqual([true, true]);
    await nextButton.trigger("click");
    await nextButton.trigger("click");

    expect(getMessagesMock).toHaveBeenCalledTimes(2);
    expect(getMessagesMock).toHaveBeenNthCalledWith(
      2,
      "security",
      30,
      30,
      undefined,
      undefined,
    );

    nextRequest.resolve(messageResponse("Second page", 100));
    await flushPromises();
    expect(wrapper.text()).toContain("Second page");
    expect([
      (previousButton.element as HTMLButtonElement).disabled,
      (nextButton.element as HTMLButtonElement).disabled,
    ]).toEqual([false, false]);
  });

  it("refreshes the list once after one mark-all-read action", async () => {
    const wrapper = await mountMessageList();
    await flushPromises();
    expect(getMessagesMock).toHaveBeenCalledTimes(1);

    await getButton(wrapper, "Mark all as read").trigger("click");
    await flushPromises();

    expect(markAllAsReadMock).toHaveBeenCalledTimes(1);
    expect(getMessagesMock).toHaveBeenCalledTimes(2);
    expect(getMessagesMock).toHaveBeenNthCalledWith(
      2,
      "security",
      30,
      0,
      undefined,
      undefined,
    );
  });
});
