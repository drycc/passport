import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";

vi.mock("../../src/services/messages", () => ({
  getMessages: vi.fn().mockResolvedValue({}),
  dealMessages: vi.fn().mockReturnValue({ count: 0, results: [] }),
  markAllAsRead: vi.fn().mockResolvedValue({}),
}));

import NavBar from "../../src/components/NavBar.vue";

const root = resolve(__dirname, "../..");

describe("Drycc brand integration", () => {
  it("declares the dark theme and Vite-processed favicon in index.html", () => {
    const html = readFileSync(resolve(root, "index.html"), "utf8");
    expect(html).toContain('name="theme-color" content="#171717"');
    expect(html).toContain('/src/assets/icons/favicon.svg');
    expect(html).toContain('/src/assets/icons/favicon.ico');
    expect(existsSync(resolve(root, "src/assets/icons/favicon.svg"))).toBe(true);
    expect(existsSync(resolve(root, "src/assets/icons/favicon.ico"))).toBe(true);
  });

  it("defines the website dark tokens and self-hosted fonts", () => {
    const css = readFileSync(resolve(root, "src/styles/unified.css"), "utf8");
    expect(css).toContain("--color-canvas: #171717");
    expect(css).toContain("--color-brand-600: #2563eb");
    expect(css).toContain("--color-brand-400: #60a5fa");
    expect(css).toContain("open-sans/webfont.css");
    expect(css).toContain("fira-mono/webfont.css");
    expect(css).not.toContain("#409eff");
  });

  it("renders the canonical mark and wordmark in the header", async () => {
    const wrapper = mount(NavBar, {
      global: {
        stubs: {
          RouterLink: { template: "<a><slot /></a>" },
          NavMenu: true,
          UserMenu: true,
        },
      },
    });
    await flushPromises();
    const logo = wrapper.get('img[alt="Drycc"]');
    expect(logo.attributes("src")).toContain("assets/icons/drycc.svg");
    expect(logo.classes()).not.toContain("brightness-0");
    expect(wrapper.text()).toContain("Drycc");
  });
});
