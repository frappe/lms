// Guards a learner marked wrong when the tutor's own answer key was the mistake.
// Added on fix/lumi-learner-fixes.
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const log = vi.hoisted(() => ({ rows: [] as Record<string, unknown>[] }))
vi.mock('frappe-ui', async (original) => ({
	...(await original<typeof import('frappe-ui')>()),
	call: vi.fn(async () => ({ entries: log.rows, running: false })),
}))

import OrderMoment from '@/components/AI/moments/OrderMoment.vue'
import {
	currentMoment,
	momentKey,
	useFlowChat,
	type Moment,
} from '@/composables/useFlowChat'
import { withLearnerKey } from '@/utils/momentKey'

describe('an exercise whose key the tutor got wrong', () => {
	const moment = {
		kind: 'order',
		prompt: 'Put the last three steps in order.',
		// The tutor sent these mixed up, so a right answer was marked wrong.
		steps: ['Implement the action', 'Verify it works', 'Start a corrective action'],
	}
	const result = {
		correct: false,
		order: ['Start a corrective action', 'Implement the action', 'Verify it works'],
	}

	it('takes the learner answer as the key', () => {
		expect(withLearnerKey(moment, result).steps).toEqual(result.order)
	})

	it('shows every step as right once the key follows the learner', () => {
		const wrapper = mount(OrderMoment, {
			props: { moment: withLearnerKey(moment, result), result: { ...result, correct: true } },
			global: { mocks: { __: (globalThis as any).__ } },
		})
		expect(wrapper.html()).not.toContain('bg-surface-amber-1')
		expect(wrapper.findAll('.lucide-circle-check')).toHaveLength(3)
	})

	// Guards rows left amber until a reload: Order copies the key once, when it mounts.
	it('draws an exercise on screen again when its key is fixed', async () => {
		const Chat = defineComponent({
			props: { item: { type: Object, required: true }, result: { type: Object, required: true } },
			setup: (props) => () =>
				h(OrderMoment, {
					key: momentKey(props.item as Moment),
					moment: props.item.moment,
					result: props.result,
				}),
		})
		const wrapper = mount(Chat, {
			props: { item: { id: 'call_1', moment }, result },
			global: { mocks: { __: (globalThis as any).__ } },
		})
		expect(wrapper.html()).toContain('bg-surface-amber-1')

		await wrapper.setProps({
			item: { id: 'call_1', moment: withLearnerKey(moment, result), keyFixed: true },
			result: { ...result, correct: true },
		})
		expect(wrapper.html()).not.toContain('bg-surface-amber-1')
	})

	const fixLog = (reply: string) => [
		{ seq: 1, type: 'user_message', content: 'BRIEF' },
		{
			seq: 2,
			type: 'assistant_message',
			content: [
				{ type: 'tool_call', id: 'm1', name: 'lms__show_moment', arguments: { moment } },
			],
		},
		{ seq: 3, type: 'tool_result', tool_call_id: 'm1', content: 'Shown to the learner.' },
		{
			seq: 4,
			type: 'user_message',
			content: `MOMENT_RESULT ${JSON.stringify({ id: 'm1', ...result })}`,
		},
		{
			seq: 5,
			type: 'assistant_message',
			content: [
				{
					type: 'tool_call',
					id: 'k1',
					name: 'lms__my_key_was_wrong',
					arguments: { moment: 'm1', idea: 0 },
				},
			],
		},
		{ seq: 6, type: 'tool_result', tool_call_id: 'k1', content: reply },
	]
	const chatWith = async (rows: Record<string, unknown>[]) => {
		log.rows = rows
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
			{ global: { provide: { $socket: socket } } }
		)
		await flushPromises()
		return chat
	}

	it('marks the exercise right once the server took the miss back', async () => {
		const chat = await chatWith(fixLog('Their answer now shows as right.'))
		expect(chat.results.value.m1.correct).toBe(true)
		expect(chat.messages.value.flatMap((m) => m.moments)[0].keyFixed).toBe(true)
	})

	// Guards an exercise shown as right while its miss still counts against the idea.
	it('leaves the exercise as it was when the fix changed nothing', async () => {
		const chat = await chatWith(fixLog('NOT_FIXED No miss is counted under key idea 0.'))
		expect(chat.results.value.m1.correct).toBe(false)
		expect(chat.messages.value.flatMap((m) => m.moments)[0].keyFixed).toBeUndefined()
	})

	// Guards Speak mode: the stage kept the exercise it showed first, so a fixed key never reached it.
	it('gives the voice stage the copy with the fixed key', () => {
		const shown: Moment = { id: 'm1', moment }
		const fixed: Moment = { id: 'm1', moment: withLearnerKey(moment, result), keyFixed: true }
		expect(currentMoment([{ moments: [fixed] }], shown)).toBe(fixed)
		expect(momentKey(currentMoment([{ moments: [fixed] }], shown)!)).not.toBe(momentKey(shown))
		// One the messages no longer hold stays as it was shown.
		expect(currentMoment([{ moments: [] }], shown)).toBe(shown)
		expect(currentMoment([{ moments: [fixed] }], null)).toBeNull()
	})

	it('marks only the picked option right for a choice', () => {
		const choice = {
			kind: 'choose',
			options: [{ text: 'A', correct: true }, { text: 'B' }],
		}
		const keyed = withLearnerKey(choice, { picked: 1 })
		expect(keyed.options.map((o: { correct: boolean }) => o.correct)).toEqual([false, true])
	})
})
