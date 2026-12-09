import { onScopeDispose, toValue, watch } from 'vue'
import type { MaybeRefOrGetter } from 'vue'
import { getSocketInstance, subscribeToDoc } from '@framework/ui/socket'
import type { RealtimeSocket } from '@framework/ui/socket'

export interface DocUpdate {
	doctype: string
	name: string
	modified?: string
}

/** Listen to a socket event for as long as the calling scope lives. */
export function useRealtimeEvent<T = unknown>(
	event: string,
	handler: (data: T) => void
): void {
	const socket = getSocketInstance()
	if (!socket) return
	const listener = (data: unknown) => handler(data as T)
	socket.on(event, listener)
	onScopeDispose(() => socket.off(event, listener))
}

/**
 * Call `onUpdate` when a document (`doc_update`) or any row of a doctype
 * (`list_update`) changes. The server may refuse the room (guests, learners on a
 * whole doctype); it then sends nothing, so this stays silent.
 */
export function useDocUpdates(
	doctype: string,
	name: MaybeRefOrGetter<string | undefined> | undefined,
	onUpdate: (update: DocUpdate) => void
): void {
	const socket = getSocketInstance()
	if (!socket) return

	watch(
		() => toValue(name),
		(docname, _, onCleanup) =>
			onCleanup(
				docname
					? subscribeToDoc(socket, doctype, docname)
					: subscribeToDoctype(socket, doctype)
			),
		{ immediate: true }
	)

	useRealtimeEvent<DocUpdate>('doc_update', (update) => {
		if (update.doctype === doctype && update.name === toValue(name))
			onUpdate(update)
	})
	useRealtimeEvent<DocUpdate>('list_update', (update) => {
		if (update.doctype === doctype && !toValue(name)) onUpdate(update)
	})
	// A reconnect drops the server's membership of doctype rooms.
	useRealtimeEvent('connect', () => {
		if (!toValue(name) && holders.get(doctype))
			socket.emit('doctype_subscribe', doctype)
	})
}

// `doctype_unsubscribe` is a bare leave, so the last holder leaves for everyone.
const holders = new Map<string, number>()

function subscribeToDoctype(socket: RealtimeSocket, doctype: string) {
	const count = holders.get(doctype) ?? 0
	if (!count) socket.emit('doctype_subscribe', doctype)
	holders.set(doctype, count + 1)
	let released = false
	return () => {
		if (released) return
		released = true
		const left = (holders.get(doctype) ?? 1) - 1
		holders.set(doctype, left)
		if (!left) socket.emit('doctype_unsubscribe', doctype)
	}
}
