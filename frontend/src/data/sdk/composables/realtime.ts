import { onScopeDispose, ref, toValue, watch, type MaybeRefOrGetter } from 'vue'
import type { Socket } from 'socket.io-client'
import { useFrappe } from '../context'

export interface ViewerEventData {
	doctype: string
	docname: string
	users: string[]
}

export interface DocumentUpdateEventData {
	doctype: string
	name: string
	modified: string
}

export interface DocTypeListUpdateEventData {
	doctype: string
	name: string
	user: string
}

// The server's doc_unsubscribe and doctype_unsubscribe are bare leaves
// (realtime/handlers.js), so a room is left only when its last holder releases it.
const holders = new WeakMap<Socket, Map<string, number>>()

/** Joins a room for one holder; the returned function releases it once. */
export function joinRoom(
	socket: Socket,
	room: 'doc' | 'doctype',
	...args: string[]
): () => void {
	const counts = holders.get(socket) ?? new Map<string, number>()
	holders.set(socket, counts)
	const key = JSON.stringify([room, ...args])
	const count = counts.get(key) ?? 0
	if (!count) socket.emit(`${room}_subscribe`, ...args)
	counts.set(key, count + 1)
	let released = false
	return () => {
		if (released) return
		released = true
		const left = (counts.get(key) ?? 1) - 1
		if (left) return void counts.set(key, left)
		counts.delete(key)
		socket.emit(`${room}_unsubscribe`, ...args)
	}
}

function useSocket(): Socket | undefined {
	const { socket } = useFrappe()
	if (!socket) {
		console.warn(
			'[frappe-vue-sdk] Socket is not enabled. Set enableSocket in the FrappeVue options.',
		)
	}
	return socket
}

/**
 * Listens to a realtime event until the calling scope is disposed.
 *
 * @example
 * useFrappeEventListener<{ status: string }>('my_event', (data) => console.log(data.status))
 */
export function useFrappeEventListener<T = any>(
	eventName: MaybeRefOrGetter<string>,
	callback: (eventData: T) => void,
) {
	const socket = useSocket()
	if (!socket) return
	const handler = (data: T) => callback(data)
	let current: string | undefined

	watch(
		() => toValue(eventName),
		(name) => {
			if (current) socket.off(current, handler)
			current = name
			socket.on(name, handler)
		},
		{ immediate: true },
	)

	onScopeDispose(() => {
		if (current) socket.off(current, handler)
	})
}

/**
 * Subscribes to one document's room: `doc_update` events for that document
 * and the list of users viewing it. Unsubscribes when the scope is disposed.
 */
export function useFrappeDocumentEventListener(
	doctype: MaybeRefOrGetter<string>,
	docname: MaybeRefOrGetter<string>,
	onUpdateCallback: (eventData: DocumentUpdateEventData) => void,
	emitOpenCloseEventsOnMount = true,
) {
	const socket = useSocket()
	const viewers = ref<string[]>([])
	let current: [string, string] | undefined
	let release: (() => void) | undefined

	const emitDocOpen = () => {
		socket?.emit('doc_open', toValue(doctype), toValue(docname))
	}
	const emitDocClose = () => {
		socket?.emit('doc_close', toValue(doctype), toValue(docname))
	}

	if (!socket) return { viewers, emitDocOpen, emitDocClose }

	const subscribe = () => {
		if (current) socket.emit('doc_subscribe', ...current)
	}
	const leave = () => {
		if (!current) return
		release?.()
		if (emitOpenCloseEventsOnMount) socket.emit('doc_close', ...current)
	}

	watch(
		() => [toValue(doctype), toValue(docname)] as [string, string],
		(next) => {
			leave()
			current = next
			viewers.value = []
			release = joinRoom(socket, 'doc', ...next)
			if (emitOpenCloseEventsOnMount) socket.emit('doc_open', ...next)
		},
		{ immediate: true },
	)

	socket.io.on('reconnect', subscribe)
	onScopeDispose(() => {
		socket.io.off('reconnect', subscribe)
		leave()
	})

	useFrappeEventListener<DocumentUpdateEventData>('doc_update', (data) => {
		if (current && data.doctype === current[0] && data.name === current[1]) {
			onUpdateCallback(data)
		}
	})

	useFrappeEventListener<ViewerEventData>('doc_viewers', (data) => {
		if (current && data.doctype === current[0] && data.docname === current[1]) {
			viewers.value = data.users
		}
	})

	return { viewers, emitDocOpen, emitDocClose }
}

/**
 * Subscribes to a doctype's room and calls back on `list_update` for that
 * doctype (a document was created, changed or deleted).
 */
export function useFrappeDocTypeEventListener(
	doctype: MaybeRefOrGetter<string>,
	onListUpdateCallback: (eventData: DocTypeListUpdateEventData) => void,
) {
	const socket = useSocket()
	if (!socket) return
	let current: string | undefined
	let release: (() => void) | undefined

	const subscribe = () => {
		if (current) socket.emit('doctype_subscribe', current)
	}

	watch(
		() => toValue(doctype),
		(next) => {
			release?.()
			current = next
			release = joinRoom(socket, 'doctype', next)
		},
		{ immediate: true },
	)

	socket.io.on('reconnect', subscribe)
	onScopeDispose(() => {
		socket.io.off('reconnect', subscribe)
		release?.()
	})

	useFrappeEventListener<DocTypeListUpdateEventData>('list_update', (data) => {
		if (data.doctype === current) onListUpdateCallback(data)
	})
}
