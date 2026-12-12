import { describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import {
	createFrappe,
	getSocketURL,
	useFrappeDocTypeEventListener,
	useFrappeDocumentEventListener,
	useFrappeEventListener,
} from '@/data/sdk'
import type { FrappeVueOptions } from '@/data/sdk'
import { flush, setupWith } from './helpers'

class Emitter {
	handlers = new Map<string, Set<(...args: any[]) => void>>()
	on(event: string, handler: (...args: any[]) => void) {
		if (!this.handlers.has(event)) this.handlers.set(event, new Set())
		this.handlers.get(event)!.add(handler)
		return this
	}
	off(event: string, handler: (...args: any[]) => void) {
		this.handlers.get(event)?.delete(handler)
		return this
	}
	trigger(event: string, ...args: any[]) {
		for (const handler of this.handlers.get(event) ?? []) handler(...args)
	}
	count(event: string) {
		return this.handlers.get(event)?.size ?? 0
	}
}

class FakeManager extends Emitter {
	constructor(public opts: Record<string, any>) {
		super()
	}
}

class FakeSocket extends Emitter {
	io: FakeManager
	emitted: any[][] = []
	connectedWith?: Record<string, string>
	connect = vi.fn(() => {
		this.connectedWith = { ...this.io.opts.extraHeaders }
	})
	disconnect = vi.fn()
	constructor(
		public url: string,
		opts: Record<string, any>,
	) {
		super()
		this.io = new FakeManager({ ...opts })
	}
	emit(...args: any[]) {
		this.emitted.push(args)
		return this
	}
}

const sockets: FakeSocket[] = []

vi.mock('socket.io-client', () => ({
	io: (url: string, opts: Record<string, any>) => {
		const socket = new FakeSocket(url, opts)
		sockets.push(socket)
		return socket
	},
}))

function withSocket<T>(fn: () => T, options: FrappeVueOptions = {}) {
	const frappe = createFrappe({ url: 'https://site.test', ...options })
	const socket = frappe.socket as unknown as FakeSocket
	return { ...setupWith(frappe, fn), socket }
}

describe('getSocketURL', () => {
	it('namespaces by site and swaps in the socket port', () => {
		expect(
			getSocketURL({
				url: 'http://localhost:8000',
				siteName: 'lms.localhost',
				socketPort: '9000',
			}),
		).toBe('http://localhost:9000/lms.localhost')
		expect(
			getSocketURL({
				url: 'https://school.frappe.io',
				siteName: 'school.frappe.io',
			}),
		).toBe('https://school.frappe.io/school.frappe.io')
	})

	it('uses the window location when there is no url', () => {
		expect(getSocketURL({ siteName: 's' })).toBe(
			`${window.location.protocol}//${window.location.hostname}:9000/s`,
		)
	})
})

describe('socket connection', () => {
	it('connects with the token and the site name header', async () => {
		const token = vi.fn(async () => 'tok-1')
		const { socket } = withSocket(() => null, {
			tokenParams: { useToken: true, token, type: 'Bearer' },
		})
		expect(socket.url).toBe('https://site.test/site.test')
		expect(socket.io.opts.withCredentials).toBe(false)
		expect(socket.connect).not.toHaveBeenCalled()
		await flush()
		expect(socket.connectedWith).toEqual({
			'X-Frappe-Site-Name': 'site.test',
			Authorization: 'Bearer tok-1',
		})
	})

	it('re-reads the token before each reconnect attempt', async () => {
		let n = 0
		const { socket } = withSocket(() => null, {
			tokenParams: { useToken: true, token: () => `tok-${++n}`, type: 'token' },
		})
		await flush()
		socket.io.trigger('reconnect_attempt', 1)
		expect(socket.io.opts.extraHeaders.Authorization).toBe('token tok-2')
	})

	it('uses cookies without token auth', async () => {
		const { socket } = withSocket(() => null, { siteName: 'other.site' })
		await flush()
		expect(socket.url).toBe('https://site.test/other.site')
		expect(socket.io.opts.withCredentials).toBe(true)
		expect(socket.connectedWith).toEqual({ 'X-Frappe-Site-Name': 'other.site' })
	})

	it('is not created when disabled', () => {
		const before = sockets.length
		const frappe = createFrappe({
			url: 'https://site.test',
			enableSocket: false,
		})
		expect(frappe.socket).toBeUndefined()
		expect(sockets.length).toBe(before)
	})
})

describe('useFrappeEventListener', () => {
	it('subscribes, follows a reactive event name and unsubscribes on dispose', () => {
		const name = ref('first')
		const received: unknown[] = []
		const { socket, stop } = withSocket(() =>
			useFrappeEventListener(name, (data) => received.push(data)),
		)
		socket.trigger('first', 1)
		name.value = 'second'
		return nextTick().then(() => {
			socket.trigger('first', 2)
			socket.trigger('second', 3)
			expect(received).toEqual([1, 3])
			stop()
			socket.trigger('second', 4)
			expect(received).toEqual([1, 3])
			expect(socket.count('first') + socket.count('second')).toBe(0)
		})
	})

	it('removes only its own handler', () => {
		const a = withSocket(() => useFrappeEventListener('evt', () => {}))
		const frappe = a.frappe
		const b = setupWith(frappe, () => useFrappeEventListener('evt', () => {}))
		expect(a.socket.count('evt')).toBe(2)
		b.stop()
		expect(a.socket.count('evt')).toBe(1)
	})
})

describe('useFrappeDocumentEventListener', () => {
	it('joins the document room, filters updates and tracks viewers', () => {
		const updates: unknown[] = []
		const { result, socket, stop } = withSocket(() =>
			useFrappeDocumentEventListener('ToDo', 'T-1', (d) => updates.push(d)),
		)
		expect(socket.emitted).toEqual([
			['doc_subscribe', 'ToDo', 'T-1'],
			['doc_open', 'ToDo', 'T-1'],
		])
		socket.trigger('doc_update', {
			doctype: 'ToDo',
			name: 'T-1',
			modified: 'm',
		})
		socket.trigger('doc_update', {
			doctype: 'ToDo',
			name: 'T-2',
			modified: 'm',
		})
		expect(updates).toEqual([{ doctype: 'ToDo', name: 'T-1', modified: 'm' }])

		socket.trigger('doc_viewers', {
			doctype: 'ToDo',
			docname: 'T-1',
			users: ['a'],
		})
		socket.trigger('doc_viewers', {
			doctype: 'ToDo',
			docname: 'T-9',
			users: ['z'],
		})
		expect(result!.viewers.value).toEqual(['a'])

		socket.io.trigger('reconnect')
		expect(socket.emitted.slice(-1)[0]).toEqual([
			'doc_subscribe',
			'ToDo',
			'T-1',
		])

		stop()
		expect(socket.emitted.slice(-2)).toEqual([
			['doc_unsubscribe', 'ToDo', 'T-1'],
			['doc_close', 'ToDo', 'T-1'],
		])
		expect(socket.count('doc_update')).toBe(0)
		expect(socket.io.count('reconnect')).toBe(0)
	})

	it('moves rooms when the document changes', async () => {
		const name = ref('T-1')
		const { socket } = withSocket(() =>
			useFrappeDocumentEventListener('ToDo', name, () => {}, false),
		)
		name.value = 'T-2'
		await nextTick()
		expect(socket.emitted).toEqual([
			['doc_subscribe', 'ToDo', 'T-1'],
			['doc_unsubscribe', 'ToDo', 'T-1'],
			['doc_subscribe', 'ToDo', 'T-2'],
		])
	})
})

describe('useFrappeDocTypeEventListener', () => {
	it('joins the doctype room and calls back for that doctype only', () => {
		const updates: unknown[] = []
		const { socket, stop } = withSocket(() =>
			useFrappeDocTypeEventListener('ToDo', (d) => updates.push(d)),
		)
		expect(socket.emitted).toEqual([['doctype_subscribe', 'ToDo']])
		socket.trigger('list_update', { doctype: 'ToDo', name: 'T-1', user: 'a' })
		socket.trigger('list_update', { doctype: 'Note', name: 'N-1', user: 'a' })
		expect(updates).toEqual([{ doctype: 'ToDo', name: 'T-1', user: 'a' }])
		stop()
		expect(socket.emitted.slice(-1)[0]).toEqual(['doctype_unsubscribe', 'ToDo'])
		expect(socket.count('list_update')).toBe(0)
	})
})

describe('shared rooms and sockets', () => {
	it('leaves a doctype room only when its last listener goes', () => {
		const { socket, frappe } = withSocket(() =>
			useFrappeDocTypeEventListener('ToDo', () => {}),
		)
		const second = setupWith(frappe, () =>
			useFrappeDocTypeEventListener('ToDo', () => {}),
		)
		expect(socket.emitted).toEqual([['doctype_subscribe', 'ToDo']])
		second.stop()
		expect(socket.emitted).toEqual([['doctype_subscribe', 'ToDo']])
	})

	it('leaves a document room only when its last listener goes', () => {
		const { socket, frappe, stop } = withSocket(() =>
			useFrappeDocumentEventListener('ToDo', 'T-1', () => {}, false),
		)
		const second = setupWith(frappe, () =>
			useFrappeDocumentEventListener('ToDo', 'T-1', () => {}, false),
		)
		second.stop()
		expect(socket.emitted).toEqual([['doc_subscribe', 'ToDo', 'T-1']])
		stop()
		expect(socket.emitted.slice(-1)[0]).toEqual([
			'doc_unsubscribe',
			'ToDo',
			'T-1',
		])
	})

	it('reuses a given socket and leaves it connected on unmount', () => {
		const existing = new FakeSocket('https://site.test/site.test', {})
		const opened = sockets.length
		const frappe = createFrappe({ socket: existing as never })
		expect(frappe.socket).toBe(existing)
		expect(sockets.length).toBe(opened)
		const { app } = setupWith(frappe, () => null)
		app.mount(document.createElement('div'))
		app.unmount()
		expect(existing.disconnect).not.toHaveBeenCalled()
	})
})
