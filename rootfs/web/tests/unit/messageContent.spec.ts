import { describe, expect, it } from "vitest";

import {
  formatMessageContent,
  safeActionUrl,
} from "../../src/utils/messageContent";

describe("formatMessageContent", () => {
  it.each([
    [
      "image event handlers",
      '<img src="x" onerror="alert(1)">',
      "&lt;img src=&quot;x&quot; onerror=&quot;alert(1)&quot;&gt;",
    ],
    [
      "SVG markup",
      '<svg onload="alert(1)"><circle /></svg>',
      "&lt;svg onload=&quot;alert(1)&quot;&gt;&lt;circle /&gt;&lt;/svg&gt;",
    ],
    [
      "script elements",
      "<script>alert(1)</script>",
      "&lt;script&gt;alert(1)&lt;/script&gt;",
    ],
    [
      "attribute breakout on supported tag names",
      '<code class="safe" onclick="alert(1)">x</code>',
      "&lt;code class=&quot;safe&quot; onclick=&quot;alert(1)&quot;&gt;x&lt;/code&gt;",
    ],
    ["unclosed bold tags", "<b>unclosed", "&lt;b&gt;unclosed"],
    ["unclosed code tags", "<code>unclosed", "&lt;code&gt;unclosed"],
    [
      "pre-escaped markup",
      "&lt;script&gt;alert(1)&lt;/script&gt;",
      "&amp;lt;script&amp;gt;alert(1)&amp;lt;/script&amp;gt;",
    ],
  ])("keeps %s escaped", (_name, input, expected) => {
    expect(formatMessageContent(input)).toBe(expected);
  });

  it("escapes text characters before rendering HTML", () => {
    expect(formatMessageContent('Tom & "Jerry" <tag> \'x\'')).toBe(
      "Tom &amp; &quot;Jerry&quot; &lt;tag&gt; &#39;x&#39;",
    );
  });

  it("restores only the supported bold and code formatting", () => {
    const container = document.createElement("div");
    container.innerHTML = formatMessageContent(
      "Before <b>bold</b> and <code>x < y</code>.",
    );

    expect(container.querySelector("strong")?.textContent).toBe("bold");
    expect(container.querySelector("code")?.textContent).toBe("x < y");
    expect(container.querySelector("strong")?.className).toContain("text-ink");
    expect(container.querySelector("code")?.className).toContain("bg-rose-500/10");
    expect(container.querySelector("code")?.className).toContain("font-mono");
    expect(container.querySelector("b")).toBeNull();
  });

  it("does not restore untrusted markup inside supported formatting", () => {
    const container = document.createElement("div");
    container.innerHTML = formatMessageContent(
      "<b>bold <img src=x onerror=alert(1)></b>",
    );

    expect(container.querySelector("strong")?.textContent).toBe(
      "bold <img src=x onerror=alert(1)>",
    );
    expect(container.querySelector("img")).toBeNull();
  });
});

describe("safeActionUrl", () => {
  it.each([
    ["a missing value", undefined],
    ["an empty value", ""],
    ["whitespace", "   "],
    ["a JavaScript URL", "javascript:alert(1)"],
    ["an obfuscated JavaScript URL", "  JaVaScRiPt:\nalert(1)"],
    ["a data URL", "data:text/html,<script>alert(1)</script>"],
    ["a protocol-relative URL", "//evil.example/x"],
    ["a control-character-obfuscated protocol-relative URL", "/\t/evil.example/x"],
    ["a C0-prefixed protocol-relative URL", "\u0001//evil.example/x"],
    ["a credential-bearing URL", "https://user:pass@example.com/x"],
    [
      "a scheme-qualified credential-bearing URL without slashes",
      "https:user:pass@example.com/x",
    ],
    [
      "a scheme-qualified credential-bearing URL with one slash",
      "https:/user:pass@example.com/x",
    ],
    ["a non-HTTP scheme", "ftp://example.com/x"],
  ])("rejects %s", (_name, value) => {
    expect(safeActionUrl(value)).toBe("");
  });

  it.each([
    "/messages/1",
    "messages/1",
    "./messages/1",
    "../messages/1",
    "?page=2",
    "#details",
    "https://example.com/x",
    "http://example.com/x",
  ])("accepts the safe URL %s", (value) => {
    expect(safeActionUrl(value)).toBe(value);
  });
});
