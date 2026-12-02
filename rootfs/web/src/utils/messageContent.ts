const ACTION_URL_BASE = 'https://messages.invalid'

function escapeHtml(content: string): string {
    return content
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;')
}

export function formatMessageContent(content: string): string {
    return escapeHtml(content)
        .replace(/&lt;b&gt;(.*?)&lt;\/b&gt;/g, '<strong class="font-semibold text-slate-800">$1</strong>')
        .replace(/&lt;code&gt;(.*?)&lt;\/code&gt;/g, '<code class="bg-rose-50 text-rose-600 px-1.5 py-0.5 rounded border border-rose-100/60 text-[0.85em] font-mono leading-none">$1</code>')
}

export function safeActionUrl(value: string | undefined): string {
    const url = value?.trim().replace(/[\t\n\r]/g, '')
    if (!url || /^[\\/]{2}/.test(url)) return ''

    try {
        const hasScheme = /^[a-zA-Z][a-zA-Z\d+.-]*:/.test(url)
        const parsed = hasScheme ? new URL(url) : new URL(url, ACTION_URL_BASE)
        if ((parsed.protocol !== 'http:' && parsed.protocol !== 'https:') || parsed.username || parsed.password) {
            return ''
        }
        if (!hasScheme && parsed.origin !== ACTION_URL_BASE) return ''
        return url
    } catch {
        return ''
    }
}
