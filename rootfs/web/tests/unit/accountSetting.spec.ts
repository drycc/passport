import { flushPromises, mount } from "@vue/test-utils";
import {
  afterAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

const {
  alertMock,
  getUserMock,
  putAccountMock,
  putAccountPasswordMock,
  getIdentityProvidersMock,
  getLinkedIdentitiesMock,
  unlinkIdentityMock,
  routerPushMock,
} = vi.hoisted(() => ({
  alertMock: vi.fn(),
  getUserMock: vi.fn(),
  putAccountMock: vi.fn(),
  putAccountPasswordMock: vi.fn(),
  getIdentityProvidersMock: vi.fn(),
  getLinkedIdentitiesMock: vi.fn(),
  unlinkIdentityMock: vi.fn(),
  routerPushMock: vi.fn(),
}));

vi.mock("../../src/services/user", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    getUser: getUserMock,
    putAccount: putAccountMock,
    putAccountPassword: putAccountPasswordMock,
  };
});

vi.mock("../../src/services/identities", () => ({
  getIdentityProviders: getIdentityProvidersMock,
  getLinkedIdentities: getLinkedIdentitiesMock,
  unlinkIdentity: unlinkIdentityMock,
}));

vi.mock("vue-router", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    useRouter: () => ({ push: routerPushMock }),
  };
});

const ORIGIN_USER = {
  username: "original-user",
  email: "origin@example.com",
  first_name: "Original",
  last_name: "User",
};
const PROFILE_SAVED = "Profile updated successfully";
const PROFILE_PENDING = "Profile update pending email confirmation";

async function mountAccountSetting() {
  const { default: AccountSetting } = await import(
    "../../src/views/AccountSetting.vue"
  );
  const wrapper = mount(AccountSetting, {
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

function getButton(wrapper: any, text: string) {
  const button = wrapper
    .findAll("button")
    .find((candidate: any) => candidate.text() === text);
  if (!button) throw new Error(`Button not found: ${text}`);
  return button;
}

async function fillPasswords(
  wrapper: any,
  values: { current: string; new: string; confirm: string },
) {
  await wrapper.get("#current-password").setValue(values.current);
  await wrapper.get("#new-password").setValue(values.new);
  await wrapper.get("#confirm-new-password").setValue(values.confirm);
}

describe("AccountSetting", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.stubGlobal("alert", alertMock);
    getUserMock.mockResolvedValue({ data: ORIGIN_USER });
    getIdentityProvidersMock.mockResolvedValue({ data: { results: [] } });
    getLinkedIdentitiesMock.mockResolvedValue({
      data: {
        results: [
          {
            id: "identity-1",
            provider: "github",
            email: "octocat@example.com",
          },
        ],
      },
    });
    putAccountMock.mockResolvedValue({ status: 204 });
    putAccountPasswordMock.mockResolvedValue({ status: 204 });
    unlinkIdentityMock.mockResolvedValue({ status: 204 });
    routerPushMock.mockResolvedValue(undefined);
  });

  afterAll(() => {
    vi.unstubAllGlobals();
  });

  it("uses an email input for the account email address", async () => {
    const wrapper = await mountAccountSetting();

    expect(wrapper.get("#new-e-mail").attributes("type")).toBe("email");
  });

  it("shows confirmation pending for a 202 without committing the origin data", async () => {
    putAccountMock.mockResolvedValue({ status: 202 });
    const wrapper = await mountAccountSetting();
    const emailInput = wrapper.get("#new-e-mail");
    const updateButton = getButton(wrapper, "Update Profile");

    await emailInput.setValue("user+tag@example.com");
    await updateButton.trigger("click");
    await flushPromises();

    expect(alertMock).toHaveBeenCalledWith(PROFILE_PENDING);
    expect(alertMock).not.toHaveBeenCalledWith(PROFILE_SAVED);
    expect(updateButton.attributes("disabled")).toBeUndefined();

    await emailInput.setValue(ORIGIN_USER.email);
    expect(updateButton.attributes("disabled")).toBeDefined();
  });

  it("commits profile data and shows saved for a 204", async () => {
    const wrapper = await mountAccountSetting();
    const updateButton = getButton(wrapper, "Update Profile");

    await wrapper.get("#first-name").setValue("Updated");
    await updateButton.trigger("click");
    await flushPromises();

    expect(alertMock).toHaveBeenCalledWith(PROFILE_SAVED);
    expect(updateButton.attributes("disabled")).toBeDefined();
  });

  it.each([
    "user+tag@example.com",
    "User.Name@Example.COM",
    "user@example.technology",
  ])("submits the valid modern email %s to the backend", async (email) => {
    const wrapper = await mountAccountSetting();

    await wrapper.get("#new-e-mail").setValue(email);
    await getButton(wrapper, "Update Profile").trigger("click");
    await flushPromises();

    expect(putAccountMock).toHaveBeenCalledWith({
      email,
      first_name: ORIGIN_USER.first_name,
      last_name: ORIGIN_USER.last_name,
    });
    expect(alertMock).toHaveBeenCalledWith(PROFILE_SAVED);
  });

  it.each([
    [
      "incomplete",
      { current: "current-password", new: "new-password", confirm: "" },
    ],
    [
      "mismatched",
      {
        current: "current-password",
        new: "new-password",
        confirm: "different-password",
      },
    ],
    [
      "short",
      { current: "current-password", new: "short", confirm: "short" },
    ],
  ])("disables and does not submit a %s password form", async (_name, values) => {
    const wrapper = await mountAccountSetting();
    await fillPasswords(wrapper, values);
    const updateButton = getButton(wrapper, "Update Passwd");

    expect(updateButton.attributes("disabled")).toBeDefined();
    await updateButton.trigger("click");
    await flushPromises();

    expect(putAccountPasswordMock).not.toHaveBeenCalled();
  });

  it("submits a valid password update and navigates after a 204", async () => {
    const wrapper = await mountAccountSetting();
    await fillPasswords(wrapper, {
      current: "current-password",
      new: "new-password",
      confirm: "new-password",
    });
    const updateButton = getButton(wrapper, "Update Passwd");

    expect(updateButton.attributes("disabled")).toBeUndefined();
    await updateButton.trigger("click");
    await flushPromises();

    expect(putAccountPasswordMock).toHaveBeenCalledWith({
      password: "current-password",
      new_password: "new-password",
    });
    expect(routerPushMock).toHaveBeenCalledWith({ path: "/" });
  });

  it("handles a rejected profile update without reporting success", async () => {
    putAccountMock.mockRejectedValue(new Error("profile update failed"));
    const wrapper = await mountAccountSetting();

    await wrapper.get("#first-name").setValue("Updated");
    await getButton(wrapper, "Update Profile").trigger("click");
    await flushPromises();

    expect(putAccountMock).toHaveBeenCalledTimes(1);
    expect(alertMock).not.toHaveBeenCalledWith(PROFILE_SAVED);
    expect(alertMock).not.toHaveBeenCalledWith(PROFILE_PENDING);
  });

  it("handles a rejected password update without navigating", async () => {
    putAccountPasswordMock.mockRejectedValue(new Error("wrong password"));
    const wrapper = await mountAccountSetting();
    await fillPasswords(wrapper, {
      current: "wrong-password",
      new: "new-password",
      confirm: "new-password",
    });

    await getButton(wrapper, "Update Passwd").trigger("click");
    await flushPromises();

    expect(putAccountPasswordMock).toHaveBeenCalledTimes(1);
    expect(routerPushMock).not.toHaveBeenCalled();
  });

  it("handles a rejected identity unlink without reporting success", async () => {
    unlinkIdentityMock.mockRejectedValue(new Error("unlink failed"));
    const wrapper = await mountAccountSetting();

    await getButton(wrapper, "Unlink Identity").trigger("click");
    await flushPromises();

    expect(unlinkIdentityMock).toHaveBeenCalledWith("identity-1");
    expect(alertMock).not.toHaveBeenCalledWith("Unlinked successfully.");
  });

  it("handles a rejected initialization request", async () => {
    getUserMock.mockRejectedValue(new Error("initialization failed"));

    const wrapper = await mountAccountSetting();

    expect(wrapper.get("#new-e-mail").exists()).toBe(true);
    expect(getIdentityProvidersMock).not.toHaveBeenCalled();
  });
});
