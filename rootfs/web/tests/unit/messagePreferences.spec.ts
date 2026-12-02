import { flushPromises, mount } from "@vue/test-utils";
import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

const {
  getPreferencesMock,
  updatePreferencesMock,
  routerPushMock,
} = vi.hoisted(() => ({
  getPreferencesMock: vi.fn(),
  updatePreferencesMock: vi.fn(),
  routerPushMock: vi.fn(),
}));

vi.mock("../../src/services/messages", () => ({
  getMessagePreferences: getPreferencesMock,
  updateMessagePreferences: updatePreferencesMock,
}));

vi.mock("vue-router", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    useRouter: () => ({ push: routerPushMock }),
  };
});

const SERVER_PREFERENCES = {
  email_alerts: false,
  push_alerts: true,
  webhook_url: "https://hooks.example.test/original",
  notify_security: false,
  notify_system: true,
  notify_product: false,
  notify_alert: true,
  notify_service: false,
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

async function mountMessagePreferences() {
  const { default: MessagePreferences } = await import(
    "../../src/views/MessagePreferences.vue"
  );
  return mount(MessagePreferences, {
    global: {
      stubs: {
        NavBar: true,
        MessageSidebar: true,
        MessageRightSidebar: true,
      },
    },
  });
}

function getSaveButton(wrapper: any) {
  const button = wrapper
    .findAll("button")
    .find((candidate: any) => candidate.text() === "Save Changes");
  if (!button) throw new Error("Save Changes button not found");
  return button;
}

async function saveWhileDisabled(wrapper: any) {
  await wrapper.vm.savePreferences();
  await flushPromises();
}

describe("MessagePreferences initialization", () => {
  let consoleErrorSpy: any;

  beforeEach(() => {
    vi.clearAllMocks();
    consoleErrorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    getPreferencesMock.mockResolvedValue({ data: SERVER_PREFERENCES });
    updatePreferencesMock.mockResolvedValue({ data: SERVER_PREFERENCES });
    routerPushMock.mockResolvedValue(undefined);
  });

  afterEach(() => {
    consoleErrorSpy.mockRestore();
  });

  it("blocks a default-value save while a slow initial GET is pending", async () => {
    const request = deferred<{ data: typeof SERVER_PREFERENCES }>();
    getPreferencesMock.mockReturnValue(request.promise);
    const wrapper = await mountMessagePreferences();
    const saveButton = getSaveButton(wrapper);

    await saveWhileDisabled(wrapper);

    expect(updatePreferencesMock).not.toHaveBeenCalled();
    expect(wrapper.get("fieldset").attributes("disabled")).toBeDefined();
    expect(saveButton.attributes("disabled")).toBeDefined();

    request.resolve({ data: SERVER_PREFERENCES });
    await flushPromises();

    expect(updatePreferencesMock).not.toHaveBeenCalled();
  });

  it("does not submit defaults after the initial GET fails", async () => {
    const request = deferred<{ data: typeof SERVER_PREFERENCES }>();
    getPreferencesMock.mockReturnValue(request.promise);
    const wrapper = await mountMessagePreferences();

    request.reject(new Error("preference initialization failed"));
    await flushPromises();
    const saveButton = getSaveButton(wrapper);
    await saveWhileDisabled(wrapper);

    expect(updatePreferencesMock).not.toHaveBeenCalled();
    expect(wrapper.get("fieldset").attributes("disabled")).toBeDefined();
    expect(saveButton.attributes("disabled")).toBeDefined();
  });

  it("enables editing with server values after successful initialization", async () => {
    const wrapper = await mountMessagePreferences();
    await flushPromises();

    const fieldset = wrapper.find("fieldset");
    expect(fieldset.exists()).toBe(true);
    expect(fieldset.attributes("disabled")).toBeUndefined();
    expect(getSaveButton(wrapper).attributes("disabled")).toBeUndefined();

    const checkboxes = wrapper.findAll('input[type="checkbox"]');
    expect(
      checkboxes.map((checkbox) => (checkbox.element as HTMLInputElement).checked),
    ).toEqual([false, true, false, true, false, true, false]);
    expect(
      (wrapper.get('input[type="url"]').element as HTMLInputElement).value,
    ).toBe("https://hooks.example.test/original");
  });

  it("submits edited preferences using the existing API mapping", async () => {
    const wrapper = await mountMessagePreferences();
    await flushPromises();
    const checkboxes = wrapper.findAll('input[type="checkbox"]');

    await checkboxes[0].setValue(true);
    await checkboxes[1].setValue(false);
    await wrapper
      .get('input[type="url"]')
      .setValue("https://hooks.example.test/updated");
    await checkboxes[2].setValue(true);
    await checkboxes[3].setValue(false);
    await checkboxes[4].setValue(true);
    await checkboxes[5].setValue(false);
    await checkboxes[6].setValue(true);
    await getSaveButton(wrapper).trigger("click");
    await flushPromises();

    expect(updatePreferencesMock).toHaveBeenCalledTimes(1);
    expect(updatePreferencesMock).toHaveBeenCalledWith({
      email_alerts: true,
      push_alerts: false,
      webhook_url: "https://hooks.example.test/updated",
      notify_security: true,
      notify_system: false,
      notify_product: true,
      notify_alert: false,
      notify_service: true,
    });
  });
});
