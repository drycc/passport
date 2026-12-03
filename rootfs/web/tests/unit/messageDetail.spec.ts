import { flushPromises, mount } from "@vue/test-utils";
import { nextTick } from "vue";
import { createMemoryHistory, createRouter } from "vue-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { globalState } from "../../src/store";

const { getMessageDetailMock } = vi.hoisted(() => ({
  getMessageDetailMock: vi.fn(),
}));

vi.mock("../../src/services/messages", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    getMessageDetail: getMessageDetailMock,
  };
});

type MessageDetailResponse = {
  data: {
    id: string;
    category: string;
    title: string;
    full_content: string;
    content: string;
    date: string;
    is_read: boolean;
    severity: string;
    action_link: string;
    action_text: string;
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

function messageResponse(id: string): MessageDetailResponse {
  return {
    data: {
      id,
      category: "system",
      title: `Message ${id}`,
      full_content: `Content for ${id}`,
      content: `Content for ${id}`,
      date: "2026-12-02T12:00:00Z",
      is_read: false,
      severity: "info",
      action_link: `/messages/${id}/action`,
      action_text: "Open message",
    },
  };
}

const wrappers: Array<ReturnType<typeof mount>> = [];

async function mountMessageDetail() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/messages/:id", component: { template: "<div />" } },
      { path: "/messages", component: { template: "<div />" } },
    ],
  });
  await router.push("/messages/A");
  await router.isReady();

  const { default: MessageDetail } = await import(
    "../../src/views/MessageDetail.vue"
  );
  const wrapper = mount(MessageDetail, {
    global: {
      plugins: [router],
      stubs: {
        NavBar: true,
        MessageSidebar: true,
        MessageRightSidebar: true,
      },
    },
  });
  wrappers.push(wrapper);
  return { wrapper, router };
}

describe("MessageDetail route requests", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    wrappers.length = 0;
    globalState.messagesVersion = 0;
  });

  afterEach(() => {
    wrappers.forEach((wrapper) => wrapper.unmount());
  });

  it("loads the new route id and clears the previous message while pending", async () => {
    const requestA = deferred<MessageDetailResponse>();
    const requestB = deferred<MessageDetailResponse>();
    getMessageDetailMock
      .mockReturnValueOnce(requestA.promise)
      .mockReturnValueOnce(requestB.promise);
    const { wrapper, router } = await mountMessageDetail();

    requestA.resolve(messageResponse("A"));
    await flushPromises();
    expect(wrapper.text()).toContain("Message A");
    expect(wrapper.text()).toContain("Content for A");

    await router.push("/messages/B");
    await nextTick();

    expect(getMessageDetailMock).toHaveBeenCalledTimes(2);
    expect(getMessageDetailMock).toHaveBeenNthCalledWith(1, "A");
    expect(getMessageDetailMock).toHaveBeenNthCalledWith(2, "B");
    expect(wrapper.text()).not.toContain("Message A");
    expect(wrapper.text()).not.toContain("Content for A");

    requestB.resolve(messageResponse("B"));
    await flushPromises();
    expect(wrapper.text()).toContain("Message B");
    expect(wrapper.text()).toContain("Content for B");
    expect(wrapper.text()).not.toContain("Content for A");
  });

  it("keeps message B when the earlier request A resolves late", async () => {
    const requestA = deferred<MessageDetailResponse>();
    const requestB = deferred<MessageDetailResponse>();
    getMessageDetailMock
      .mockReturnValueOnce(requestA.promise)
      .mockReturnValueOnce(requestB.promise);
    const { wrapper, router } = await mountMessageDetail();

    await router.push("/messages/B");
    await nextTick();
    expect(getMessageDetailMock).toHaveBeenNthCalledWith(2, "B");

    requestB.resolve(messageResponse("B"));
    await flushPromises();
    expect(wrapper.text()).toContain("Content for B");

    requestA.resolve(messageResponse("A"));
    await flushPromises();
    expect(wrapper.text()).toContain("Message B");
    expect(wrapper.text()).toContain("Content for B");
    expect(wrapper.text()).not.toContain("Message A");
    expect(wrapper.text()).not.toContain("Content for A");
  });

  it("keeps loading for request B when stale request A settles", async () => {
    const requestA = deferred<MessageDetailResponse>();
    const requestB = deferred<MessageDetailResponse>();
    getMessageDetailMock
      .mockReturnValueOnce(requestA.promise)
      .mockReturnValueOnce(requestB.promise);
    const { wrapper, router } = await mountMessageDetail();

    await router.push("/messages/B");
    await nextTick();
    requestA.resolve(messageResponse("A"));
    await flushPromises();

    expect((wrapper.vm as unknown as { loading: boolean }).loading).toBe(true);
    expect(wrapper.text()).not.toContain("Content for A");

    requestB.resolve(messageResponse("B"));
    await flushPromises();
    expect((wrapper.vm as unknown as { loading: boolean }).loading).toBe(false);
    expect(wrapper.text()).toContain("Content for B");
  });

  it("invalidates message state after the detail response succeeds", async () => {
    const request = deferred<MessageDetailResponse>();
    getMessageDetailMock.mockReturnValue(request.promise);
    const { wrapper } = await mountMessageDetail();

    await flushPromises();
    expect(globalState.messagesVersion).toBe(0);

    request.resolve(messageResponse("A"));
    await flushPromises();
    expect(wrapper.text()).toContain("Message A");
    expect(globalState.messagesVersion).toBe(1);
  });
});
