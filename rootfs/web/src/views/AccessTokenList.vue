<!-- App list page -->
<template>
<div class="min-h-screen bg-canvas flex flex-col font-sans" :id="'vue-content-'+Math.random().toString(36).substring(2)">
    <nav-bar />
    <main class="max-w-[1600px] w-full mx-auto p-6 flex flex-col lg:flex-row gap-6 flex-1">
        <account-sidebar :is-access-token-active="true"  />
        <section class="flex-1 flex flex-col">
            <access-token-delete ref="accessTokenDelete" v-if="isShowDelete"
              :token="token"
              @closeDelete="closeDelete"
            />
            
            <!-- Table Card -->
            <div class="bg-surface rounded-lg shadow-sm border border-line overflow-hidden flex-1 flex flex-col min-h-[600px]">
                <!-- Header -->
                <div class="px-6 py-5 border-b border-line-soft flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                    <div>
                        <h2 class="text-lg font-medium text-ink">Access Tokens</h2>
                        <p class="text-sm text-ink-400 mt-1">Generate and manage API tokens to authenticate with third-party integrations.</p>
                    </div>
                </div>

                <!-- Table Content -->
                <div class="w-full overflow-x-auto">
                    <table class="w-full text-left text-sm text-ink-300">
                        <thead class="bg-surface-2/50 border-b border-line text-ink-400 text-xs tracking-wider font-medium">
                            <tr>
                                <th class="px-6 py-4">ID</th>
                                <th class="px-6 py-4">Application</th>
                                <th class="px-6 py-4">Scope</th>
                                <th class="px-6 py-4">Created</th>
                                <th class="px-6 py-4">Updated</th>
                                <th class="px-6 py-4">Expires</th>
                                <th class="px-6 py-4 text-right w-16"></th>
                            </tr>
                        </thead>
                        <tbody class="divide-y divide-line-soft">
                            <tr v-for="(token, index) in tokens" :key="index" class="hover:bg-brand-500/10 transition-colors">
                                <td class="px-6 py-4 font-mono text-xs text-ink-400">{{ token.id }}</td>
                                <td class="px-6 py-4 font-medium text-ink">{{ token.application }}</td>
                                <td class="px-6 py-4">{{ token.scope }}</td>
                                <td class="px-6 py-4 whitespace-nowrap">{{ token.created }}</td>
                                <td class="px-6 py-4 whitespace-nowrap">{{ token.updated }}</td>
                                <td class="px-6 py-4 whitespace-nowrap">{{ token.expires }}</td>
                                <td class="px-6 py-4 text-right whitespace-nowrap">
                                  <button @click="showDelete(index)" class="text-ink-400 hover:text-rose-300 hover:bg-rose-500/10 p-2 rounded-md transition-colors" title="Delete token">
                                    <Trash2 class="w-4 h-4" />
                                  </button>
                                </td>
                            </tr>
                            <tr v-if="!tokens || tokens.length === 0">
                                <td colspan="7" class="px-6 py-16">
                                    <div class="flex flex-col items-center justify-center text-center">
                                        <div class="w-16 h-16 bg-surface-2 border border-line-soft rounded-full flex items-center justify-center mb-4">
                                            <div class="w-10 h-10 border border-line bg-surface rounded-full flex items-center justify-center shadow-sm">
                                                <div class="w-4 h-[2px] bg-line rounded-full"></div>
                                            </div>
                                        </div>
                                        <h3 class="text-lg font-medium text-ink mb-1">No access tokens</h3>
                                        <p class="text-sm text-ink-400 max-w-sm">You haven't generated any access tokens yet. Create one via Drycc CLI to authenticate API requests.</p>
                                    </div>
                                </td>
                            </tr>
                        </tbody>
                    </table>
                </div>
            </div>
        </section>

        <!-- Right Sidebar (Token Info & Help) -->
        <aside class="hidden xl:flex flex-col w-[280px] flex-shrink-0 gap-5">
            <!-- About Tokens -->
            <div class="bg-surface rounded border border-line overflow-hidden">
                <div class="px-5 py-3.5 border-b border-line-soft bg-surface">
                    <h3 class="text-[13px] font-semibold text-ink-200">Security Guidance</h3>
                </div>
                <div class="p-5">
                    <p class="text-[12px] text-ink-400 leading-relaxed mb-4">
                        Treat your tokens like passwords. Never share them or hardcode them directly into your application source code.
                    </p>
                   <a href="https://oauth.net/security/" target="_blank" class="text-[12px] font-medium text-brand-400 hover:text-brand-300 flex items-center gap-1 transition-colors">
                        Learn more about SSO
                    </a>
                </div>
            </div>

            <!-- Need Help? -->
            <div class="bg-surface rounded border border-line overflow-hidden">
                <div class="px-5 py-3.5 border-b border-line-soft bg-surface">
                    <h3 class="text-[13px] font-semibold text-ink-200">Need Help?</h3>
                </div>
                <div class="p-0">
                    <ul class="divide-y divide-line-soft">
                        <li>
                            <a href="https://www.drycc.dev" target="_blank" rel="noopener noreferrer" class="px-5 py-3 text-[12px] text-ink-300 hover:text-ink hover:bg-surface-2 flex items-center justify-between transition-colors w-full">

                                <span>API Documentation</span>
                                <i data-lucide="external-link" class="w-3.5 h-3.5 text-ink-400"></i>
                            </a>
                        </li>
                        <li>
                            <a href="https://drycc.slack.com/" target="_blank" rel="noopener noreferrer" class="px-5 py-3 text-[12px] text-ink-300 hover:text-ink hover:bg-surface-2 flex items-center justify-between transition-colors w-full">
                                <span>Community Support</span>
                                <i data-lucide="external-link" class="w-3.5 h-3.5 text-ink-400"></i>
                            </a>
                        </li>
                    </ul>
                </div>
            </div>
        </aside>
    </main>
    <main-footer />
</div>
</template>

<script lang="ts">
import NavBar from "../components/NavBar.vue";
import {onBeforeMount, reactive, toRefs} from 'vue'
import AccountSidebar from "../components/AccountSidebar.vue";
import MainFooter from "../components/MainFooter.vue";
import AccessTokenDelete from "../components/AccessTokenDelete.vue"
import { Trash2 } from "lucide-vue-next"

import {dealAccessTokenList, getAccessTokenList, deleteAccessToken} from "../services/tokens";

export default {
    name: "AccessTokenList",
    components: {
        'nav-bar': NavBar,
        'account-sidebar': AccountSidebar,
        'main-footer': MainFooter,
        'access-token-delete': AccessTokenDelete,
        Trash2
    },
    setup() {
        const state = reactive({
            tokens: [],
            token: Object,
            isShowDelete: false,
        })

        onBeforeMount(async () => {
            await fetchAccessTokenList()
        })

        const fetchAccessTokenList = (async () => {
            let res = await getAccessTokenList()
            state.tokens = res.data ? dealAccessTokenList(res) : []
        })

        const showDelete = (index) => {
            state.isShowDelete = true
            state.token = state.tokens.slice(index, index + 1)[0];
        }

        const closeDelete = (param) => {
            state.isShowDelete = false
            if (param.hasAccessTokenDeleted) {
                fetchAccessTokenList()
            }
        }

        return {
            ...toRefs(state),
            showDelete,
            closeDelete
        }
    },
}

</script>

<style scoped>
/* Styles removed in favor of Tailwind CSS framework classes */
</style>
