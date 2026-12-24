/**
 * A learner's message shows the moment they send it. The chat used to wait for the server's copy
 * to come back, which takes from a blink to a few seconds, so a sent message seemed lost.
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest, MockResponse } from './helpers/frappe'

const server = {
	rows: [] as Record<string, unknown>[],
	accept: null as null | (() => void),
	refuse: null as null | ((error: string) => void),
	requests: [] as MockRequest[],
}

beforeEach(() => {
	;({ requests: server.requests } = installFrappe((req) =>
		methodOf(req).endsWith('.run')
			? new Promise<MockResponse>((resolve) => {
					server.accept = () => resolve(message({}))
					server.refuse = (error) =>
						resolve({ status: 417, data: { message: error } })
				})
			: message({ entries: server.rows, running: false }),
	))
})

import { MOMENT_RESULT, SENDING, useFlowChat } from '@/composables/useFlowChat'

const mountChat = async (options: Parameters<typeof useFlowChat>[1] = {}) => {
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
				chat = useFlowChat(ref('session-1'), options)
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
		expect(server.requests.map((req) => [req.method, methodOf(req)])).toEqual([
			['POST', 'lms.lms.ai.api.session_entries'],
			['POST', 'frappe.flow.api.api.run'],
			['POST', 'lms.lms.ai.api.session_entries'],
		])
	})

	it('goes away when the server refuses it', async () => {
		server.rows = []
		const { chat } = await mountChat()

		void chat.send('Hello')
		await flushPromises()
		expect(texts(chat)).toEqual(['user: Hello'])

		server.refuse?.('This conversation is closed.')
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

describe('a spoken message', () => {
	const sentParams = (method: string) =>
		JSON.parse(server.requests.find((req) => methodOf(req) === method)?.data)

	it('is marked as spoken for a lesson reply, never for Flow', async () => {
		const lesson = 'lms.lms.ai.api.lesson_reply'
		const { chat } = await mountChat({ runMethod: lesson })
		await chat.send('In the warehouse', { spoken: true })
		expect(sentParams(lesson)).toMatchObject({ spoken: 1 })

		server.requests.length = 0
		const { chat: flow } = await mountChat()
		void flow.send('In the warehouse', { spoken: true })
		await flushPromises()
		expect(sentParams('frappe.flow.api.api.run')).not.toHaveProperty('spoken')
	})
})
