<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import NavBar from '../components/NavBar.vue'
import MessageSidebar from '../components/MessageSidebar.vue'
import { ArrowLeft, Bell, ShieldAlert, Cpu, Activity, Info, AlertTriangle, AlertCircle, Clock, ChevronRight } from 'lucide-vue-next'
import MessageRightSidebar from '../components/MessageRightSidebar.vue'
import { getMessageDetail, dealMessageDetail } from '../services/messages'
import { formatMessageContent, safeActionUrl } from '../utils/messageContent'
import { invalidateMessages } from '../store'

const route = useRoute()
const router = useRouter()

const message = ref<any>(null)
const loading = ref(false)
let latestRequestId = 0

const loadMessage = async (messageId: string) => {
    const requestId = ++latestRequestId
    loading.value = true
    message.value = null
    try {
        const res = await getMessageDetail(messageId)
        if (requestId !== latestRequestId) return
        message.value = dealMessageDetail(res)
        invalidateMessages()
    } catch (e) {
        if (requestId !== latestRequestId) return
        console.error('Failed to fetch message detail', e)
        message.value = {
            id: messageId,
            category: 'system',
            title: 'Message Details',
            fullContent: 'Failed to load message content.',
            date: '',
            severity: 'info'
        }
    } finally {
        if (requestId === latestRequestId) loading.value = false
    }
}

watch(() => route.params.id, (id) => {
    void loadMessage(id as string)
}, { immediate: true })

// Custom parser: no external prose or brittle global CSS
const parsedContent = computed(() => {
    if (!message.value) return '';
    const text = formatMessageContent(message.value.fullContent);
    const lines = text.split('\n');
    let html = '';
    let inList = false;
    
    lines.forEach((line) => {
        const trimmed = line.trim();
        if (trimmed.startsWith('•') || trimmed.startsWith('-')) {
            if (!inList) {
                // Start unordered list with proper vertical spacing
                html += '<ul class="my-5 space-y-3.5">';
                inList = true;
            }
            const liText = trimmed.substring(1).trim();
            // Customize bullet styling and alignment
            html += `<li class="flex items-start"><span class="mr-3 mt-2 inline-flex w-1.5 h-1.5 rounded-full bg-line flex-shrink-0"></span><span class="flex-1 leading-relaxed text-ink-300">${liText}</span></li>`;
        } else {
            if (inList) {
                html += '</ul>';
                inList = false;
            }
            if (trimmed === '') {
                // Convert blank line to vertical spacing
                html += '<div class="h-6"></div>'; 
            } else {
                // Regular paragraph
                html += `<div class="mb-1 leading-relaxed text-ink-300">${trimmed}</div>`;
            }
        }
    });
    
    if (inList) html += '</ul>';
    return html;
})

const actionUrl = computed(() => safeActionUrl(message.value?.actionLink))

const getCategoryIndicator = (category: string, severity: string) => {
    const map: Record<string, any> = {
        'system': { icon: Info, bg: 'bg-brand-500/10', text: 'text-brand-300', ring: 'ring-brand-400/20', badgeBg: 'bg-brand-500/10', badgeBorder: 'border-brand-400/30' },
        'security': { icon: ShieldAlert, bg: 'bg-brand-500/10', text: 'text-brand-300', ring: 'ring-brand-400/20', badgeBg: 'bg-brand-500/10', badgeBorder: 'border-line' },
        'alert': { icon: AlertTriangle, bg: 'bg-rose-500/10', text: 'text-rose-300', ring: 'ring-rose-500/30', badgeBg: 'bg-rose-500/10', badgeBorder: 'border-rose-500/30' },
        'product': { icon: Cpu, bg: 'bg-emerald-500/10', text: 'text-emerald-300', ring: 'ring-emerald-500/30', badgeBg: 'bg-emerald-500/10', badgeBorder: 'border-emerald-500/30' },
        'service': { icon: Activity, bg: 'bg-brand-500/10', text: 'text-brand-300', ring: 'ring-brand-400/20', badgeBg: 'bg-brand-500/10', badgeBorder: 'border-brand-400/30' }
    }
    if (severity === 'error') return { icon: AlertCircle, bg: 'bg-rose-500/10', text: 'text-rose-300', ring: 'ring-rose-500/30', badgeBg: 'bg-rose-500/10', badgeBorder: 'border-rose-500/30' }
    if (severity === 'warning') return { icon: ShieldAlert, bg: 'bg-amber-500/10', text: 'text-amber-300', ring: 'ring-amber-500/30', badgeBg: 'bg-amber-500/10', badgeBorder: 'border-amber-500/30' } 
    return map[category] || { icon: Bell, bg: 'bg-surface', text: 'text-ink-300', ring: 'ring-line', badgeBg: 'bg-canvas', badgeBorder: 'border-line' }
}
</script>

<template>
<div class="min-h-screen bg-canvas flex flex-col font-sans">
    <NavBar />
    <main class="max-w-[1600px] w-full mx-auto p-6 flex flex-col lg:flex-row gap-6 flex-1">
        <MessageSidebar />
  <!-- Main content area -->
  <section class="flex-1 flex flex-col w-full min-w-0">
      <div v-if="message" class="bg-surface rounded-lg shadow-sm border border-line min-h-[600px] flex flex-col flex-1 overflow-hidden">
          
          <!-- Navbar: minimal mode -->
          <div class="px-6 py-4 flex items-center border-b border-line-soft bg-surface-2/40">
              <button @click="router.push('/messages')" class="inline-flex items-center text-sm font-medium text-ink-400 hover:text-ink transition-colors focus:outline-none">
                  <ArrowLeft class="w-4 h-4 mr-2 text-ink-400" />
                  Back to Inbox
              </button>
          </div>

          <!-- Header section: strong visual hierarchy -->
          <div class="px-8 md:px-12 pt-10 pb-8 border-b border-line-soft">
              <div class="flex items-start gap-4 md:gap-5">
                  <!-- Category icon container -->
                  <div class="w-12 h-12 rounded-full flex items-center justify-center flex-shrink-0 ring-4 mt-0.5" 
                       :class="[getCategoryIndicator(message.category, message.severity).bg, getCategoryIndicator(message.category, message.severity).ring]">
                      <component :is="getCategoryIndicator(message.category, message.severity).icon" class="w-6 h-6" 
                                 :class="getCategoryIndicator(message.category, message.severity).text" />
                  </div>
                  
                  <!-- Text details area -->
                  <div class="flex-1 w-full min-w-0">
                      <h1 class="text-xl md:text-[22px] font-bold text-ink tracking-tight leading-tight mb-3">
                          {{ message.title }}
                      </h1>
                      
                      <div class="flex flex-wrap items-center gap-3 text-[11px] font-medium text-ink-400">
                          <span class="inline-flex items-center px-2 py-0.5 rounded border uppercase tracking-wider font-semibold"
                                :class="[getCategoryIndicator(message.category, message.severity).badgeBg, getCategoryIndicator(message.category, message.severity).badgeBorder, getCategoryIndicator(message.category, message.severity).text]">
                              {{ message.category }}
                          </span>
                          <span class="flex items-center gap-1.5 opacity-80">
                              <Clock class="w-3 h-3" />
                              {{ message.date }}
                          </span>
                      </div>
                  </div>
              </div>
          </div>

          <!-- Content body -->
          <div class="px-8 md:px-12 py-10 flex-1">
              <div class="max-w-3xl">
                  <!-- Message body (HTML rendered after parsing) -->
                  <div class="text-[15px]" v-html="parsedContent"></div>

                  <!-- Action button (flows naturally after body) -->
                  <div v-if="actionUrl" class="mt-12">
                      <a :href="actionUrl" target="_blank" rel="noopener noreferrer" class="inline-flex items-center justify-center gap-2 px-5 py-2.5 bg-brand-600 hover:bg-brand-700 text-white text-sm font-semibold rounded-lg shadow-sm transition-all focus:outline-none">
                          {{ message.actionText }}
                          <ChevronRight class="w-4 h-4 opacity-80" />
                      </a>
                  </div>
              </div>
          </div>
          
      </div>
  </section>

  <!-- Right sidebar -->
  <MessageRightSidebar />
    </main>
</div>
</template>
