<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import NavBar from '../components/NavBar.vue'
import MessageSidebar from '../components/MessageSidebar.vue'
import { useRoute } from 'vue-router'
import { Bell, ShieldAlert, Cpu, Activity, Info, AlertTriangle, ChevronRight, Search, MailOpen, X } from 'lucide-vue-next'
import MessageRightSidebar from '../components/MessageRightSidebar.vue'
import { getMessages, dealMessages, markAllAsRead as apiMarkAllAsRead } from '../services/messages'
import { globalState, invalidateMessages } from '../store'

const route = useRoute()

// Define message categories
const tabs = [
  { id: 'all', label: 'All Messages' },
  { id: 'unread', label: 'Unread', icon: MailOpen },
  { id: 'system', label: 'System', icon: Info },
  { id: 'product', label: 'Product Updates', icon: Cpu },
  { id: 'security', label: 'Security', icon: ShieldAlert },
  { id: 'alert', label: 'Alerts', icon: AlertTriangle },
  { id: 'service', label: 'Service', icon: Activity }
]

const messages = ref<any[]>([])
const loading = ref(false)
const totalCount = ref(0)
const limit = ref(30)
const offset = ref(0)
const searchQuery = ref('')

const currentCategory = computed(() => {
    return (route.query.category as string) || 'all'
})

const filteredMessages = computed(() => messages.value)

const hasPrevious = computed(() => offset.value > 0)
const hasNext = computed(() => offset.value + messages.value.length < totalCount.value)

let latestRequestId = 0

const fetchMessages = async () => {
    const requestId = ++latestRequestId
    loading.value = true
    try {
        const category = currentCategory.value === 'all' || currentCategory.value === 'unread'
            ? undefined
            : currentCategory.value
        const isRead = currentCategory.value === 'unread' ? false : undefined
        const res = await getMessages(category, limit.value, offset.value, isRead, searchQuery.value || undefined)
        const payload = dealMessages(res)
        if (requestId !== latestRequestId) return
        messages.value = payload.results
        totalCount.value = payload.count
    } catch (e) {
        console.error('Failed to fetch messages', e)
    } finally {
        if (requestId === latestRequestId) loading.value = false
    }
}

watch(() => route.query.category, () => {
    offset.value = 0
    searchQuery.value = ''
    fetchMessages()
})

const handleSearch = () => {
    offset.value = 0
    fetchMessages()
}

const clearSearch = () => {
    searchQuery.value = ''
    offset.value = 0
    fetchMessages()
}

onMounted(() => {
    fetchMessages()
})

const handleMarkAllAsRead = async () => {
    try {
        await apiMarkAllAsRead()
        messages.value.forEach(m => m.isRead = true)
        invalidateMessages()
    } catch (e) {
        console.error('Failed to mark all as read', e)
    }
}

// Refresh when other components signal that message read-state changed.
watch(() => globalState.messagesVersion, () => {
    fetchMessages()
})

const goPreviousPage = async () => {
    if (loading.value || !hasPrevious.value) return
    offset.value = Math.max(0, offset.value - limit.value)
    await fetchMessages()
}

const goNextPage = async () => {
    if (loading.value || !hasNext.value) return
    offset.value += limit.value
    await fetchMessages()
}

// Helper: get category icon and color
const getCategoryIndicator = (category: string, severity: string) => {
    const map: Record<string, any> = {
        'system': { icon: Info, bg: 'bg-brand-500/10', text: 'text-brand-400' },
        'security': { icon: ShieldAlert, bg: 'bg-brand-500/10', text: 'text-brand-400' },
        'alert': { icon: AlertTriangle, bg: 'bg-rose-500/10', text: 'text-rose-400' },
        'product': { icon: Cpu, bg: 'bg-emerald-500/10', text: 'text-emerald-500' },
        'service': { icon: Activity, bg: 'bg-brand-500/10', text: 'text-brand-300' }
    }
    
    // Use warning color directly for severe errors or warnings
    if (severity === 'error') {
        return { icon: AlertTriangle, bg: 'bg-rose-500/10', text: 'text-rose-400' }
    }
    if (severity === 'warning') {
        return { icon: ShieldAlert, bg: 'bg-amber-500/10', text: 'text-amber-300' }
    }
    
    return map[category] || { icon: Bell, bg: 'bg-surface', text: 'text-ink-400' }
}

const getCategoryName = (category: string) => {
    const found = tabs.find(t => t.id === category)
    return found ? found.label : category
}
</script>

<template>
<div class="min-h-screen bg-canvas flex flex-col font-sans">
    <NavBar />
    <main class="max-w-[1600px] w-full mx-auto p-6 flex flex-col lg:flex-row gap-6 flex-1">
        <MessageSidebar />
  <!-- Main content: message list -->
  <section class="flex-1 flex flex-col w-full min-w-0">
      <div class="bg-surface rounded-lg shadow-sm border border-line overflow-hidden flex flex-col flex-1 h-full min-h-[600px]">
          
          <!-- Header: title and description -->
          <div class="px-8 pt-8 pb-6 border-b border-line-soft flex flex-col md:flex-row md:items-end justify-between gap-4 bg-surface">
              <div>
                  <h1 class="text-2xl font-bold text-ink tracking-tight flex items-center gap-3 mb-1">
                      Inbox
                      <span v-if="messages.filter(m => !m.isRead).length > 0" class="px-2 py-0.5 bg-brand-500/10 text-brand-400 text-xs font-bold rounded-full border border-brand-400/30">
                          {{ messages.filter(m => !m.isRead).length }} New
                      </span>
                      <span v-if="loading" class="text-xs text-ink-400 font-normal">Loading...</span>
                  </h1>
                  <p class="text-[13px] text-ink-400">Manage all your notifications and system alerts.</p>
              </div>
              
              <!-- Right side: search input -->
              <div class="relative w-full md:w-64">
                  <div class="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none">
                      <Search class="h-4 w-4 text-ink-400" />
                  </div>
                  <input 
                      v-model="searchQuery"
                      type="text" 
                      class="block w-full pl-9 pr-8 py-1.5 border border-line rounded-lg leading-5 bg-surface-2 hover:bg-surface-2 text-ink placeholder-ink-400 focus:outline-none focus:ring-2 focus:ring-brand-400/30 focus:border-brand-400 sm:text-sm transition-all shadow-sm"
                      placeholder="Search messages..."
                      @keyup.enter="handleSearch"
                  />
                  <button v-if="searchQuery" @click="clearSearch" class="absolute inset-y-0 right-0 pr-2.5 flex items-center text-ink-400 hover:text-ink-200">
                      <X class="h-3.5 w-3.5" />
                  </button>
              </div>
          </div>

          <!-- Message list -->
          <div class="flex-1 flex flex-col overflow-y-auto">
              <div v-if="filteredMessages.length === 0" class="flex-1 flex flex-col items-center justify-center p-12 text-center text-ink-400">
                  <div class="w-16 h-16 bg-surface-2 rounded-full flex items-center justify-center mb-4 border border-line-soft">
                      <Bell class="w-6 h-6 text-ink-400 opacity-50" />
                  </div>
                  <p class="text-base font-medium text-ink-200">No messages found</p>
                  <p class="text-sm mt-1">You're all caught up in this category.</p>
              </div>

              <!-- List content -->
                <div v-else class="divide-y divide-line-soft">
                    <router-link 
                        v-for="msg in filteredMessages" 
                        :key="msg.id" 
                        :to="`/messages/${msg.id}`"
                        class="group block transition-colors relative overflow-hidden bg-surface hover:bg-surface-2/70 p-6"
                    >
                          <div class="flex gap-4 md:gap-5">
                              <!-- Category icon container -->
                              <div class="flex-shrink-0 self-start w-11 h-11 rounded-full flex items-center justify-center border-2 border-line shadow-[0_2px_6px_rgba(0,0,0,0.04)]" :class="getCategoryIndicator(msg.category, msg.severity).bg">
                                <component :is="getCategoryIndicator(msg.category, msg.severity).icon" class="w-5 h-5" :class="getCategoryIndicator(msg.category, msg.severity).text" />
                            </div>

                            <!-- Main content area -->
                            <div class="flex-1 min-w-0 pr-8">
                                <div class="flex flex-col md:flex-row md:items-center gap-1.5 md:gap-3 mb-1.5">
                                    <h3 class="text-[15px] truncate transition-colors tracking-tight" :class="msg.isRead ? 'text-ink-400 font-medium' : 'text-ink font-bold'">
                                        {{ msg.title }}
                                    </h3>
                                    <span class="hidden md:inline-block px-2 py-0.5 rounded-md bg-surface text-ink-400 text-[10px] font-semibold uppercase tracking-widest border border-line/50">
                                        {{ getCategoryName(msg.category) }}
                                    </span>
                                </div>
                                <p class="text-sm leading-relaxed line-clamp-2 md:pr-10 transition-colors" :class="msg.isRead ? 'text-ink-400 font-normal' : 'text-ink-400 font-medium'">
                                    {{ msg.content }}
                                </p>
                                <div class="mt-3 flex items-center gap-3 text-[11px] font-medium transition-colors" :class="msg.isRead ? 'text-ink-400/80' : 'text-ink-400'">
                                      <span>{{ msg.date }}</span>
                                      <div class="w-1 h-1 rounded-full bg-line md:hidden"></div>
                                      <span class="md:hidden text-brand-400">{{ getCategoryName(msg.category) }}</span>
                                  </div>
                              </div>

                              <!-- Detail arrow (shown on hover) -->
                              <div class="absolute right-6 top-1/2 -translate-y-1/2 opacity-0 group-hover:opacity-100 group-hover:translate-x-1 transition-all duration-200">
                                  <ChevronRight class="w-5 h-5 text-ink-400" />
                              </div>
                          </div>
                      </router-link>
              </div>
          </div>

          <!-- Bottom action bar -->
          <div class="p-4 border-t border-line-soft bg-surface-2/50 flex justify-between items-center text-xs text-ink-400 mt-auto">
              <div class="flex items-center gap-4">
                  <span>Showing {{ filteredMessages.length }} of {{ totalCount }} messages</span>
                  <button class="disabled:text-ink-500" :disabled="loading || !hasPrevious" @click="goPreviousPage">Previous</button>
                  <button class="disabled:text-ink-500" :disabled="loading || !hasNext" @click="goNextPage">Next</button>
              </div>
              <router-link to="/messages/preferences" class="font-medium text-brand-400 hover:text-brand-200 transition-colors">Message Preferences</router-link>
          </div>
      </div>
  </section>

  <!-- Right sidebar -->
  <MessageRightSidebar />
    </main>
</div>
</template>

<style scoped>
.hide-scrollbar::-webkit-scrollbar {
  display: none;
}
.hide-scrollbar {
  -ms-overflow-style: none;
  scrollbar-width: none;
}
</style>
