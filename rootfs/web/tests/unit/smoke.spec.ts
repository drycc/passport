import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import Dropdown from "../../src/components/Dropdown.vue";

describe("Vue test harness", () => {
  it("mounts a component and opens its dropdown", async () => {
    const wrapper = mount(Dropdown, {
      props: {
        triggerLabel: "Account",
        triggerIcon: { render: () => null },
        items: [{ label: "Documentation", href: "https://drycc.dev/topics/" }],
      },
    });

    expect(wrapper.get("button").text()).toBe("Account");
    expect(wrapper.get("ul").classes()).not.toContain(
      "ui-top-dropdown__menu--open",
    );

    await wrapper.get('[tabindex="0"]').trigger("click");

    expect(wrapper.get("ul").classes()).toContain(
      "ui-top-dropdown__menu--open",
    );
    expect(wrapper.get('a[href="https://drycc.dev/topics/"]').text()).toBe(
      "Documentation",
    );
  });
});
