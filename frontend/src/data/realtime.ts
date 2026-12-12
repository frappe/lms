import { onScopeDispose, toValue, watch } from 'vue'
import type { MaybeRefOrGetter } from 'vue'
import { joinRoom, useFrappe, useFrappeEventListener } from './sdk'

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
	if (useFrappe().socket) useFrappeEventListener<T>(event, handler)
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
	const { socket } = useFrappe()
	if (!socket) return

	watch(
		() => toValue(name),
		(docname, _, onCleanup) =>
			onCleanup(
				docname
					? joinRoom(socket, 'doc', doctype, docname)
					: joinRoom(socket, 'doctype', doctype)
			),
		{ immediate: true }
	)
	// A reconnect drops the server's membership of the rooms.
	const rejoin = () => {
		const docname = toValue(name)
		if (docname) socket.emit('doc_subscribe', doctype, docname)
		else socket.emit('doctype_subscribe', doctype)
	}
	socket.io.on('reconnect', rejoin)
	onScopeDispose(() => socket.io.off('reconnect', rejoin))

	useFrappeEventListener<DocUpdate>('doc_update', (update) => {
		if (update.doctype === doctype && update.name === toValue(name))
			onUpdate(update)
	})
	useFrappeEventListener<DocUpdate>('list_update', (update) => {
		if (update.doctype === doctype && !toValue(name)) onUpdate(update)
	})
}
