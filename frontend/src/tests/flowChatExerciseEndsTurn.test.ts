/**
 * An exercise on screen ends Lumi's turn. A model can keep writing after show_moment, praising an
 * answer the learner has not given; the chat shows none of it, in the log or while it streams.
 */
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const log = vi.hoisted(() => ({ rows: [] as Record<string, unknown>[] }))

vi.mock('frappe-ui', () => ({
	call: vi.fn(async () => ({ entries: log.rows, running: false })),
}))

import { useFlowChat } from '@/composables/useFlowChat'

const match = { kind: 'match', prompt: 'Match each person to their role.' }

const exerciseTurn = (learner: string) => [
	{ seq: 1, type: 'user_message', content: learner },
	{
		seq: 2,
		type: 'assistant_message',
		content: [
			{ type: 'text', text: 'Right, a call from home counts.' },
			{ type: 'tool_call', id: 'm1', name: 'lms__show_moment', arguments: { moment: match } },
		],
	},
	{ seq: 3, type: 'tool_result', tool_call_id: 'm1', content: 'Shown to the learner.' },
	{
		seq: 4,
		type: 'assistant_message',
		content: [{ type: 'text', text: 'Good work matching those.' }],
	},
]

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

describe('an exercise ends the turn', () => {
	it('drops what Lumi wrote after the exercise, before the answer', async () => {
		log.rows = exerciseTurn('A call from home?')
		const { chat } = await mountChat()

		const lumi = chat.messages.value.filter((message) => message.role === 'assistant')
		expect(lumi.map((message) => message.text)).toEqual(['Right, a call from home counts.'])
		expect(lumi[0].moments).toHaveLength(1)
	})

	it('shows her reply once the learner has answered', async () => {
		log.rows = [
			...exerciseTurn('A call from home?'),
			{ seq: 5, type: 'user_message', content: 'MOMENT_RESULT {"id":"m1"}' },
			{
				seq: 6,
				type: 'assistant_message',
				content: [{ type: 'text', text: 'All four right.' }],
			},
		]
		const { chat } = await mountChat()

		expect(chat.messages.value.at(-1)?.text).toBe('All four right.')
	})

	it('keeps the words streaming after the exercise off screen', async () => {
		log.rows = exerciseTurn('A call from home?').slice(0, 3)
		const { chat, handlers } = await mountChat()

		handlers['flow:event']({
			session_id: 'session-1',
			type: 'text_delta',
			text: 'Good work matching those.',
		})
		expect(chat.partial.value).toBe('')
	})

	it('still streams a reply when no exercise is on screen', async () => {
		log.rows = [{ seq: 1, type: 'user_message', content: 'Hello' }]
		const { chat, handlers } = await mountChat()

		handlers['flow:event']({ session_id: 'session-1', type: 'text_delta', text: 'Hi Meera.' })
		expect(chat.partial.value).toBe('Hi Meera.')
	})
})
