import { ref } from 'vue'
import { useFrappe, useFrappeCache, useFrappeGetCall } from '@/data'
import { sessionStore } from '@/stores/session'

// Slide-over panel visibility (module-level singleton, CRM pattern). Both the
// sidebar trigger and the panel import this directly.
export const panelVisible = ref(false)

export function toggleNotifications() {
	panelVisible.value = !panelVisible.value
}

export function openNotifications() {
	panelVisible.value = true
}

export function closeNotifications() {
	panelVisible.value = false
}

const NOTIFICATIONS = 'lms.lms.notifications.get_notifications'
const UNREAD_COUNT = 'lms.lms.notifications.get_unread_notification_count'
const NOTIFICATION_LOG = 'frappe.desk.doctype.notification_log.notification_log'

// One list of ALL notifications (read + unread), like CRM. Unread state is
// shown per-row with a dot. Read while the panel is open, so each open refetches.
export function useNotifications() {
	return useFrappeGetCall(
		() => (panelVisible.value ? NOTIFICATIONS : null),
		undefined,
		undefined,
		{ persist: true }
	)
}

// How many are unread, for whoever wants to show it: the desk sidebar's badge
// and the You page's Notifications row.
//
// This used to be a component-local ref inside AppSidebar, fed by a resource
// carrying `cache: 'Unread Notifications Count'` — the exact shape that caused
// bbf030fc5 and 1298a0dae. createResource returns the FIRST instance for a
// cache key and never rebinds its onSuccess, so a remounted sidebar's ref would
// stay at zero forever while the cached resource kept writing into the
// unmounted one. It also meant the count only existed if AppSidebar had been
// mounted, which on a phone it never is: `markAsRead` reached for the cached
// resource by name and quietly found nothing.
//
// Module-level state has neither problem. Nothing here closes over a component.
export const unreadCount = ref(0)

/** No-op for a signed-out visitor, who has no notifications to count. */
export async function loadUnreadCount() {
	if (!sessionStore().user) return
	const { message } = await useFrappe().call.get(UNREAD_COUNT)
	unreadCount.value = message || 0
}

async function afterMarking() {
	await Promise.all([
		useFrappeCache().invalidate([NOTIFICATIONS]),
		loadUnreadCount(),
	])
}

export async function markAsRead(name: string) {
	await useFrappe().call.post(`${NOTIFICATION_LOG}.mark_as_read`, {
		docname: name,
	})
	await afterMarking()
}

export async function markAllAsRead() {
	await useFrappe().call.post(`${NOTIFICATION_LOG}.mark_all_as_read`)
	await afterMarking()
}
