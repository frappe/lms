/**
 * What Flow adds for the model, and exercise calls that failed, stay off the learner's screen.
 *
 * On a chat that began on an earlier day, Flow appends a <today> note to every learner message.
 * A show_moment call whose arguments do not fit the tool fails, and the model sends it again: the
 * failed one must not show as a second, often empty, exercise.
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { installFrappe, message } from './helpers/frappe'

const log = { rows: [] as Record<string, unknown>[] }

beforeEach(() => {
	installFrappe(() => message({ entries: log.rows, running: false }))
})

import { useFlowChat } from '@/composables/useFlowChat'

const TODAY = '\n<today>Today is Friday, 2026-12-11.</today>'
const spot = { kind: 'spot', prompt: 'Tap every security event.', segments: [] }

const mountChat = async () => {
	let chat!: ReturnType<typeof useFlowChat>
	const socket = {
		on: () => {},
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
	return chat
}

const showMoment = (id: string, args: Record<string, unknown>) => ({
	type: 'tool_call',
	id,
	name: 'lms__show_moment',
	arguments: args,
})

describe("Flow's notes in a learner's message", () => {
	it('shows only what the learner typed', async () => {
		log.rows = [{ seq: 1, type: 'user_message', content: `yes${TODAY}` }]
		const chat = await mountChat()

		expect(chat.messages.value[0].text).toBe('yes')
	})

	it('hides a memory note too', async () => {
		log.rows = [
			{
				seq: 1,
				type: 'user_message',
				content: 'I run the night shift\n<memory>\nWhat you know:\n- m1: works nights\n</memory>',
			},
		]
		const chat = await mountChat()

		expect(chat.messages.value[0].text).toBe('I run the night shift')
	})

	it('still reads an exercise answer the note was added to', async () => {
		log.rows = [
			{ seq: 1, type: 'user_message', content: 'yes' },
			{ seq: 2, type: 'assistant_message', content: [showMoment('m1', { moment: spot })] },
			{ seq: 3, type: 'tool_result', tool_call_id: 'm1', content: 'Shown to the learner.' },
			{
				seq: 4,
				type: 'user_message',
				content: `MOMENT_RESULT {"id":"m1","correct":true}${TODAY}`,
			},
		]
		const chat = await mountChat()

		expect(chat.results.value.m1).toMatchObject({ correct: true })
	})
})

describe('an exercise call that failed', () => {
	it('is not shown; the one sent again is', async () => {
		log.rows = [
			{ seq: 1, type: 'user_message', content: 'yes' },
			{
				seq: 2,
				type: 'assistant_message',
				content: [showMoment('bad', { kind: 'spot', segments: '[{"text": "Hi"}]' })],
			},
			{
				seq: 3,
				type: 'tool_result',
				tool_call_id: 'bad',
				content: '5 validation errors for show_moment',
				is_error: true,
			},
			{ seq: 4, type: 'assistant_message', content: [showMoment('good', { moment: spot })] },
			{ seq: 5, type: 'tool_result', tool_call_id: 'good', content: 'Shown to the learner.' },
		]
		const chat = await mountChat()

		const moments = chat.messages.value.flatMap((message) => message.moments)
		expect(moments.map((moment) => moment.id)).toEqual(['good'])
	})
})
