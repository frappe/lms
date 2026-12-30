/**
 * A learner's message shows the moment they send it. The chat used to wait for the server's copy
 * to come back, which takes from a blink to a few seconds, so a sent message seemed lost.
 */
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const server = vi.hoisted(() => ({
	rows: [] as Record<string, unknown>[],
	accept: null as null | (() => void),
	refuse: null as null | ((error: Error) => void),
}))

vi.mock('frappe-ui', () => ({
	call: vi.fn((method: string) =>
		method.endsWith('.run')
			? new Promise<void>((resolve, reject) => {
					server.accept = resolve
					server.refuse = reject
				})
			: Promise.resolve({ entries: server.rows, running: false }),
	),
}))

import { MOMENT_RESULT, SENDING, useFlowChat } from '@/composables/useFlowChat'

const mountChat = async () => {
	let chat!: ReturnType<typeof useFlowChat>
	const handlers: Record<string, (event: unknown) => void> = {}
	const socket = {
		on: (name: string, handler: (event: unknown) => void) => (handlers[name] = handler),
		off: () => {},
		emit: (_name: string, _session: string, ack?: (a: unknown) => void) =>
			ack?.({ subscribed: true }),
	}
	mount(
		defineComponent({
			setup() {
				chat = useFlowChat(ref('session-1'))
				return () => h('div')
			},
		}),
		{ global: { provide: { $socket: socket } } },
	)
	await flushPromises()
	return { chat, handlers }
}

const texts = (chat: ReturnType<typeof useFlowChat>) =>
	chat.messages.value.map((message) => `${message.role}: ${message.text}`)

describe('a sent message', () => {
	it('shows before the server has taken it, and once after', async () => {
		server.rows = [{ seq: 1, type: 'assistant_message', content: 'What is your role?' }]
		const { chat, handlers } = await mountChat()

		void chat.send('I am a product engineer')
		await flushPromises()
		expect(texts(chat)).toEqual([
			'assistant: What is your role?',
			'user: I am a product engineer',
		])
		// Marked as on its way, so a role-play does not count it as a reply the server holds.
		expect(chat.messages.value.at(-1)?.key).toBe(SENDING)

		handlers['flow:event']({
			session_id: 'session-1',
			seq: 2,
			type: 'user_message',
			content: 'I am a product engineer',
		})
		server.rows = []
		server.accept?.()
		await flushPromises()
		expect(texts(chat)).toEqual([
			'assistant: What is your role?',
			'user: I am a product engineer',
		])
		expect(chat.messages.value.at(-1)?.key).not.toBe(SENDING)
	})

	it('goes away when the server refuses it', async () => {
		server.rows = []
		const { chat } = await mountChat()

		void chat.send('Hello')
		await flushPromises()
		expect(texts(chat)).toEqual(['user: Hello'])

		// The shape frappe-ui's call() rejects with: the reason is in messages, not message.
		server.refuse?.(
			Object.assign(new Error('/api/method/lms.lms.ai.api.run ValidationError'), {
				messages: ['This conversation is closed.'],
			}),
		)
		await flushPromises()
		expect(texts(chat)).toEqual([])
		expect(chat.error.value).toBe('This conversation is closed.')
	})

	it('stays hidden when it is an exercise answer', async () => {
		server.rows = []
		const { chat } = await mountChat()

		void chat.send(MOMENT_RESULT + '{"id":"m1","correct":true}')
		await flushPromises()
		expect(texts(chat)).toEqual([])
	})
})
