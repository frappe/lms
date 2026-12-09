import { describe, expect, it, vi } from 'vitest'
import { defineComponent } from 'vue'
import { mount } from '@vue/test-utils'
import { useDocUpdates } from '@/data/realtime'
import type { DocUpdate } from '@/data/realtime'

function fakeSocket() {
	const listeners = new Map<string, Set<(data: unknown) => void>>()
	return {
		emit: vi.fn(),
		on: (event: string, handler: (data: unknown) => void) => {
			if (!listeners.has(event)) listeners.set(event, new Set())
			listeners.get(event)!.add(handler)
		},
		off: (event: string, handler: (data: unknown) => void) =>
			listeners.get(event)?.delete(handler),
		serverSends: (event: string, data: unknown) =>
			listeners.get(event)?.forEach((handler) => handler(data)),
		listening: () => [...listeners.values()].reduce((n, s) => n + s.size, 0),
	}
}

function follow(
	socket: ReturnType<typeof fakeSocket>,
	doctype: string,
	name: string | undefined,
	onUpdate: (update: DocUpdate) => void
) {
	return mount(
		defineComponent({
			setup: () => useDocUpdates(doctype, name, onUpdate),
			render: () => null,
		}),
		{ global: { provide: { $socket: socket } } }
	)
}

describe('useDocUpdates', () => {
	it('joins the doctype room, hears its rows and leaves on unmount', () => {
		const socket = fakeSocket()
		const onUpdate = vi.fn()
		const wrapper = follow(socket, 'LMS Course', undefined, onUpdate)
		expect(socket.emit).toHaveBeenCalledWith('doctype_subscribe', 'LMS Course')

		socket.serverSends('list_update', { doctype: 'LMS Batch', name: 'b' })
		socket.serverSends('list_update', { doctype: 'LMS Course', name: 'c' })
		expect(onUpdate).toHaveBeenCalledTimes(1)

		wrapper.unmount()
		expect(socket.emit).toHaveBeenLastCalledWith(
			'doctype_unsubscribe',
			'LMS Course'
		)
		expect(socket.listening()).toBe(0)
	})

	it('joins one document room and hears only that document', () => {
		const socket = fakeSocket()
		const onUpdate = vi.fn()
		const wrapper = follow(socket, 'LMS Course', 'c1', onUpdate)
		expect(socket.emit).toHaveBeenCalledWith(
			'doc_subscribe',
			'LMS Course',
			'c1'
		)

		socket.serverSends('doc_update', { doctype: 'LMS Course', name: 'c2' })
		socket.serverSends('doc_update', { doctype: 'LMS Course', name: 'c1' })
		expect(onUpdate).toHaveBeenCalledWith({ doctype: 'LMS Course', name: 'c1' })
		expect(onUpdate).toHaveBeenCalledTimes(1)

		wrapper.unmount()
		expect(socket.emit).toHaveBeenLastCalledWith(
			'doc_unsubscribe',
			'LMS Course',
			'c1'
		)
	})

	it('stays quiet when the server refuses the join', () => {
		// A refused join gets no reply at all from the server.
		const socket = fakeSocket()
		const onUpdate = vi.fn()
		const wrapper = follow(socket, 'LMS Quiz', undefined, onUpdate)
		expect(() => wrapper.unmount()).not.toThrow()
		expect(onUpdate).not.toHaveBeenCalled()
		expect(socket.emit).toHaveBeenLastCalledWith(
			'doctype_unsubscribe',
			'LMS Quiz'
		)
	})
})
