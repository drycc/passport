import { describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";

vi.mock("../../src/store", () => ({
  globalState: { dashboardUrl: "/" },
}));

import NavMenu from "../../src/components/NavMenu.vue";

describe("website links", () => {
  it("points navigation resources at current drycc.dev routes", () => {
    const wrapper = mount(NavMenu);
    const hrefs = wrapper
      .findAll("a")
      .map((link) => link.attributes("href"))
      .filter(Boolean) as string[];
    expect(hrefs).toContain("https://drycc.dev/topics/");
    expect(hrefs).toContain("https://drycc.dev/topics/community/");
    expect(hrefs).toContain("https://drycc.dev/topics/roadmap-releases/");
    expect(hrefs).toContain("https://drycc.dev/topics/zh-cn-roadmap-roadmap/");
    for (const href of hrefs) {
      expect(href).not.toMatch(/^https:\/\/(?:www\.)?drycc\.dev\/(?:blog|community)\/$/);
      expect(href).not.toContain("/docs/");
      expect(href).not.toContain("www.drycc.dev");
    }
  });
});
