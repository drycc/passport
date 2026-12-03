import axios, { AxiosError } from "axios";
import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
  type MockInstance,
} from "vitest";

const LOGIN_PATH = "/user/login/";
const AUTHENTICATION_REQUIRED =
  "Authentication credentials were not provided.";

function createAxiosError(status: number, data: unknown) {
  const config = {
    url: "/user/password/",
    method: "put",
    headers: {
      Authorization: "Bearer header-secret",
      "Content-Type": "application/json",
    },
    data: JSON.stringify({
      password: "old-secret",
      new_password: "new-secret",
    }),
    responseConfigMarker: "full-response-config",
  };
  const response = {
    status,
    statusText: "Error",
    headers: {},
    config,
    data,
  };

  return new AxiosError(
    `Request failed with status code ${status}`,
    String(status),
    config as never,
    undefined,
    response as never,
  );
}

describe("Axios response interceptors", () => {
  let api: any;
  let alertMock: ReturnType<typeof vi.fn>;
  let redirectMock: MockInstance;
  let consoleSpies: MockInstance[];

  beforeEach(async () => {
    axios.interceptors.request.clear();
    axios.interceptors.response.clear();
    vi.resetModules();
    alertMock = vi.fn();
    vi.stubGlobal("alert", alertMock);
    redirectMock = vi
      .spyOn(window.location, "replace")
      .mockImplementation(() => undefined);
    consoleSpies = [
      vi.spyOn(console, "debug").mockImplementation(() => undefined),
      vi.spyOn(console, "error").mockImplementation(() => undefined),
      vi.spyOn(console, "info").mockImplementation(() => undefined),
      vi.spyOn(console, "log").mockImplementation(() => undefined),
      vi.spyOn(console, "warn").mockImplementation(() => undefined),
    ];

    ({ default: api } = await import("../../src/utils/axios.js"));
  });

  afterEach(() => {
    axios.interceptors.request.clear();
    axios.interceptors.response.clear();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  function rejectWith(error: AxiosError) {
    api.defaults.adapter = vi.fn(() => Promise.reject(error));
  }

  it("returns the original fulfilled response, including a 202 response", async () => {
    const response = {
      status: 202,
      statusText: "Accepted",
      headers: {},
      config: {},
      data: { pending: true },
    };
    api.defaults.adapter = vi.fn(() => Promise.resolve(response));

    const result = await api.get("/user/");

    expect(result).toBe(response);
  });

  it.each([
    [
      "a string body",
      "Invalid request payload",
      "Invalid request payload",
    ],
    [
      "field validation arrays in an object body",
      {
        email: ["Enter a valid email address."],
        username: ["This username is already taken."],
      },
      "email: Enter a valid email address.; username: This username is already taken.",
    ],
    [
      "an array body containing strings and objects",
      ["First validation error", { detail: "Second validation error" }],
      "First validation error; Second validation error",
    ],
  ])("normalizes 400 %s without replacing the Axios error", async (_name, data, message) => {
    const error = createAxiosError(400, data);
    rejectWith(error);

    await expect(api.get("/user/")).rejects.toBe(error);

    expect(alertMock).toHaveBeenCalledTimes(1);
    expect(alertMock).toHaveBeenCalledWith(message);
    expect(redirectMock).not.toHaveBeenCalled();
  });

  it("shows the backend wrong-current-password 400 detail and preserves the error", async () => {
    const error = createAxiosError(400, {
      detail: "Current password does not match",
    });
    rejectWith(error);

    await expect(
      api.put("/user/password/", {
        password: "old-secret",
        new_password: "new-secret",
      }),
    ).rejects.toBe(error);

    expect(alertMock).toHaveBeenCalledTimes(1);
    expect(alertMock).toHaveBeenCalledWith("Current password does not match");
    expect(redirectMock).not.toHaveBeenCalled();
  });

  it("handles a 403 with missing detail and notifies with its message", async () => {
    const error = createAxiosError(403, {
      message: "You do not have permission.",
    });
    rejectWith(error);

    await expect(api.get("/user/")).rejects.toBe(error);

    expect(alertMock).toHaveBeenCalledTimes(1);
    expect(alertMock).toHaveBeenCalledWith("You do not have permission.");
    expect(redirectMock).not.toHaveBeenCalled();
  });

  it("handles a 403 with non-string detail without throwing a TypeError", async () => {
    const error = createAxiosError(403, {
      detail: { reason: "Access denied" },
    });
    rejectWith(error);

    await expect(api.get("/user/")).rejects.toBe(error);

    expect(alertMock).toHaveBeenCalledTimes(1);
    expect(alertMock).toHaveBeenCalledWith("reason: Access denied");
    expect(redirectMock).not.toHaveBeenCalled();
  });

  it("retains the credentials-required 403 redirect", async () => {
    const error = createAxiosError(403, {
      detail: AUTHENTICATION_REQUIRED,
    });
    rejectWith(error);

    await expect(api.get("/user/")).rejects.toBe(error);

    expect(redirectMock).toHaveBeenCalledTimes(1);
    expect(redirectMock).toHaveBeenCalledWith(LOGIN_PATH);
    expect(alertMock).not.toHaveBeenCalled();
  });

  it.each([
    [
      "an object body",
      { detail: ["The requested resource was not found."] },
    ],
    ["a string body", "The requested resource was not found."],
  ])("normalizes 404 %s and preserves the Axios error", async (_name, data) => {
    const error = createAxiosError(404, data);
    rejectWith(error);

    await expect(api.get("/missing/")).rejects.toBe(error);

    expect(alertMock).toHaveBeenCalledTimes(1);
    expect(alertMock).toHaveBeenCalledWith(
      "The requested resource was not found.",
    );
  });

  it("keeps the expected 401 redirect and preserves the Axios error", async () => {
    const error = createAxiosError(401, { detail: "Unauthorized" });
    rejectWith(error);

    await expect(api.get("/user/")).rejects.toBe(error);

    expect(redirectMock).toHaveBeenCalledTimes(1);
    expect(redirectMock).toHaveBeenCalledWith(LOGIN_PATH);
    expect(alertMock).not.toHaveBeenCalled();
  });

  it("preserves an Axios error that has no response", async () => {
    const error = new AxiosError("Network Error", AxiosError.ERR_NETWORK);
    rejectWith(error);

    await expect(api.get("/user/")).rejects.toBe(error);

    expect(alertMock).not.toHaveBeenCalled();
    expect(redirectMock).not.toHaveBeenCalled();
  });

  it("never logs password bodies, authorization headers, or the response config", async () => {
    const error = createAxiosError(400, {
      detail: "Current password does not match",
    });
    rejectWith(error);

    try {
      await api.put("/user/password/", {
        password: "old-secret",
        new_password: "new-secret",
      });
    } catch {
      // The notification regression is covered by the behavioral tests above.
    }

    const consoleOutput = consoleSpies
      .flatMap((spy) => spy.mock.calls)
      .map((args) =>
        args
          .map((value) => {
            if (typeof value === "string") return value;
            try {
              return JSON.stringify(value);
            } catch {
              return String(value);
            }
          })
          .join(" "),
      )
      .join("\n");

    expect(consoleOutput).not.toContain("old-secret");
    expect(consoleOutput).not.toContain("new-secret");
    expect(consoleOutput.toLowerCase()).not.toContain("authorization");
    expect(consoleOutput).not.toContain("header-secret");
    expect(consoleOutput).not.toContain("responseConfigMarker");
    expect(consoleOutput).not.toContain("full-response-config");
  });
});
