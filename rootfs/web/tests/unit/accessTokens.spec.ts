import { flushPromises, mount } from "@vue/test-utils";
import {
  afterAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

import { dealAccessTokenList } from "../../src/services/tokens";

const { alertMock, deleteMock, getMock } = vi.hoisted(() => ({
  alertMock: vi.fn(),
  deleteMock: vi.fn(),
  getMock: vi.fn(),
}));

vi.mock("../../src/utils/axios", () => ({
  default: {
    get: getMock,
    delete: deleteMock,
  },
}));

const TOKEN_METADATA = {
  id: 42,
  application: "CI Deploy",
  expires: "2027-03-04T05:06:07Z",
  scope: "openid profile",
  created: "2026-01-02T03:04:05Z",
  updated: "2026-02-03T04:05:06Z",
};
const RAW_TOKEN = "raw-token-secret-do-not-render";

function tokenResponse(token: object = TOKEN_METADATA) {
  return { data: { results: [token] } };
}

async function mountAccessTokenList() {
  const { default: AccessTokenList } = await import(
    "../../src/views/AccessTokenList.vue"
  );
  const wrapper = mount(AccessTokenList, {
    global: {
      stubs: {
        NavBar: true,
        AccountSidebar: true,
        MainFooter: true,
      },
    },
  });
  await flushPromises();
  return wrapper;
}

async function mountAccessTokenDelete(token: object = TOKEN_METADATA) {
  const { default: AccessTokenDelete } = await import(
    "../../src/components/AccessTokenDelete.vue"
  );
  return mount(AccessTokenDelete, {
    props: { token },
  });
}

describe("access token metadata", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.stubGlobal("alert", alertMock);
    getMock.mockResolvedValue(tokenResponse());
    deleteMock.mockResolvedValue({ status: 204 });
  });

  afterAll(() => {
    vi.unstubAllGlobals();
  });

  it("maps every metadata field without retaining a token field", () => {
    expect(dealAccessTokenList(tokenResponse())).toStrictEqual([
      TOKEN_METADATA,
    ]);
  });

  it("renders metadata-only API rows in the token list", async () => {
    const wrapper = await mountAccessTokenList();

    expect(wrapper.text()).toContain(String(TOKEN_METADATA.id));
    expect(wrapper.text()).toContain(TOKEN_METADATA.application);
    expect(wrapper.text()).toContain(TOKEN_METADATA.scope);
    expect(wrapper.text()).toContain(TOKEN_METADATA.created);
    expect(wrapper.text()).toContain(TOKEN_METADATA.expires);
    const headings = wrapper.findAll("thead th").map((heading) => heading.text());
    expect(headings).not.toContain("Updated");
    expect(wrapper.get("section").classes()).toContain("min-w-0");
    expect(wrapper.get('[role="region"]').classes()).toContain("overflow-x-auto");
    expect(wrapper.get("table").classes()).toContain("min-w-[38rem]");
  });

  it("does not render a raw token or token column for a legacy API row", async () => {
    getMock.mockResolvedValue(
      tokenResponse({ ...TOKEN_METADATA, token: RAW_TOKEN }),
    );
    const wrapper = await mountAccessTokenList();

    expect(wrapper.text()).not.toContain(RAW_TOKEN);
    const headings = wrapper.findAll("thead th").map((heading) => heading.text());
    expect(headings).not.toContain("Token");
  });

  it("renders identifying metadata in the delete dialog", async () => {
    const wrapper = await mountAccessTokenDelete();

    expect(wrapper.text()).toContain(String(TOKEN_METADATA.id));
    expect(wrapper.text()).toContain(TOKEN_METADATA.application);
    expect(wrapper.text()).toContain(TOKEN_METADATA.scope);
    expect(wrapper.text()).not.toContain(RAW_TOKEN);
  });

  it("does not render a raw token supplied to the delete dialog", async () => {
    const wrapper = await mountAccessTokenDelete({
      ...TOKEN_METADATA,
      token: RAW_TOKEN,
    });

    expect(wrapper.text()).not.toContain(RAW_TOKEN);
  });

  it("deletes the selected token through its existing ID endpoint", async () => {
    const wrapper = await mountAccessTokenDelete();
    const confirmButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "Yes");
    expect(confirmButton).toBeDefined();

    await confirmButton!.trigger("click");
    await flushPromises();

    expect(deleteMock).toHaveBeenCalledTimes(1);
    expect(deleteMock).toHaveBeenCalledWith("/user/tokens/42");
    expect(wrapper.emitted("closeDelete")).toEqual([
      [{ hasAccessTokenDeleted: true }],
    ]);
  });
});
