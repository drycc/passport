<template>
    <ul id="menu-navigator" class="flex flex-wrap items-center justify-center gap-1 list-none m-0 p-0 text-sm font-medium">
        <li class="relative">
            <a class="flex items-center gap-1.5 px-2.5 py-1.5 text-sm font-medium text-ink-200 bg-surface border border-transparent rounded-lg hover:bg-surface-2 transition-all focus:outline-none group" :href="globalState.dashboardUrl">
                <LayoutGrid class="w-4 h-4 text-brand-400" aria-hidden="true" />
                <span>Dashboard</span>
            </a>
        </li>
        <li class="relative hidden md:block">
            <a class="flex items-center gap-1.5 px-2.5 py-1.5 text-sm font-medium text-ink-200 bg-surface border border-transparent rounded-lg hover:bg-surface-2 transition-all focus:outline-none group" href="https://drycc.dev/topics/zh-cn-roadmap-roadmap/" target="_blank" rel="noopener noreferrer">
                <Zap class="w-4 h-4 text-brand-400 opacity-80" aria-hidden="true" />

                <span>What's New</span>
            </a>
        </li>
        <li class="relative">
            <dropdown
                trigger-id="menu-nav"
                menu-id="ui-nav-menu-resources"
                trigger-label="Resources"
                :trigger-icon="resourcesTriggerIcon"
                :items="resourceItems"
                :menu-width="226"
            >
                <template #trigger>
                    <button class="flex items-center gap-1.5 px-2.5 py-1.5 text-sm font-medium text-ink-200 bg-surface border border-transparent rounded-lg hover:bg-surface-2 transition-all focus:outline-none group" type="button">
                        <component class="w-4 h-4 text-brand-400 opacity-80" aria-hidden="true" :is="resourcesTriggerIcon" />
                        <span>Resources</span>
                    </button>
                </template>
            </dropdown>
        </li>
    </ul>
</template>

<script lang="ts">
import { markRaw } from "vue";
import { MessageSquare, FileText, Bookmark, BookOpen, LayoutGrid, Zap } from "lucide-vue-next";
import Dropdown from "./Dropdown.vue";
import { globalState } from "../store";

export default {
    name: "NavMenu",
    components: { LayoutGrid, Zap, Dropdown },
    setup() {
        return { globalState }
    },
    data() {
        return {
            isMenuActived: false,
            resourcesTriggerIcon: markRaw(Bookmark),
            resourceItems: [
                {
                    key: "docs",
                    label: "Documentation",
                    href: "https://drycc.dev/topics/",
                    icon: markRaw(FileText),
                    external: true
                },
                {
                    key: "community",
                    label: "Community Support",
                    href: "https://drycc.dev/topics/community/",
                    icon: markRaw(MessageSquare),
                    external: true
                },
                {
                    key: "blog",
                    label: "Release Notes",
                    href: "https://drycc.dev/topics/roadmap-releases/",
                    icon: markRaw(BookOpen),
                    external: true
                },
            ]
        }
    }
}

</script>

<style scoped>
/* Scoped styles removed */
</style>
