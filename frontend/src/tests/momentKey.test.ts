// Guards a learner marked wrong when the tutor's own answer key was the mistake.
// Added on fix/lumi-learner-fixes.
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { mount } from '@vue/test-utils'
import OrderMoment from '@/components/AI/moments/OrderMoment.vue'
import { momentKey, type Moment } from '@/composables/useFlowChat'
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

	it('marks only the picked option right for a choice', () => {
		const choice = {
			kind: 'choose',
			options: [{ text: 'A', correct: true }, { text: 'B' }],
		}
		const keyed = withLearnerKey(choice, { picked: 1 })
		expect(keyed.options.map((o: { correct: boolean }) => o.correct)).toEqual([false, true])
	})
})
