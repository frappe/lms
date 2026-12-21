// Guards an exercise giving the answer away on a miss: the tutor asks instead.
// Added on fix/lumi-learner-fixes.
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import FillMoment from '@/components/AI/moments/FillMoment.vue'
import BuildMoment from '@/components/AI/moments/BuildMoment.vue'
import MatchMoment from '@/components/AI/moments/MatchMoment.vue'
import SortMoment from '@/components/AI/moments/SortMoment.vue'
import ChooseMoment from '@/components/AI/moments/ChooseMoment.vue'
import SpotMoment from '@/components/AI/moments/SpotMoment.vue'

const mountWith = (
	component: any,
	moment: Record<string, unknown>,
	result: Record<string, unknown>
) =>
	mount(component, {
		props: { moment, result, id: 'm1' },
		global: { mocks: { __: (globalThis as any).__ } },
	})

describe('a missed exercise does not show the right answer', () => {
	it('fill the blanks', () => {
		const wrapper = mountWith(
			FillMoment,
			{
				kind: 'fill',
				text: 'Leave of up to ___ months on top of regular leave.',
				answers: ['three'],
				extra_pieces: ['six'],
			},
			{ correct: false, filled: ['six'] }
		)
		expect(wrapper.get('button').text()).toBe('six')
		// The words stay in view, as they were before the check, with none marked as right.
		const pieces = wrapper.get('[data-testid="fill-pieces"]')
		expect(pieces.text()).toContain('three')
		expect(pieces.html()).not.toContain('green')
	})

	it('build', () => {
		const wrapper = mountWith(
			BuildMoment,
			{
				kind: 'build',
				slots: [{ label: 'Copies of the complaint', answer: 'Six' }],
				extra_pieces: ['Two'],
			},
			{ correct: false, filled: ['Two'] }
		)
		expect(wrapper.text()).not.toContain('Six')
	})

	it('match', () => {
		const wrapper = mountWith(
			MatchMoment,
			{
				kind: 'match',
				pairs: [
					{ left: 'The employer acts', right: 'One month' },
					{ left: 'Either side appeals', right: '90 days' },
				],
			},
			{ correct: false, matched: ['90 days', 'One month'] }
		)
		expect(wrapper.text()).not.toContain('Answer:')
	})

	it('sort', () => {
		const wrapper = mountWith(
			SortMoment,
			{
				kind: 'sort',
				buckets: ['Report to the IC', 'Handle with your manager'],
				items: [{ text: 'Comments on your clothes', bucket: 0 }],
			},
			{ correct: false, placed: [1] }
		)
		expect(wrapper.text()).not.toContain('Belongs in')
		expect(wrapper.html()).not.toContain('border-dashed')
	})

	it('choose: only the pick is marked, and no why gives the answer', () => {
		const wrapper = mountWith(
			ChooseMoment,
			{
				kind: 'choose',
				prompt: 'What is the better step?',
				options: [
					{ text: 'Wait for it to happen again', why: 'Waiting lets it go on.' },
					{ text: 'Raise it early', correct: true, why: 'Early is better.' },
				],
			},
			{ correct: false, picked: 0 }
		)
		expect(wrapper.text()).not.toContain('Early is better.')
		expect(wrapper.html()).not.toContain('bg-surface-green-1')
		expect(wrapper.text()).toContain('Your pick')
	})

	it('spot: says so when none of the picks was the issue', () => {
		const wrapper = mountWith(
			SpotMoment,
			{
				kind: 'spot',
				prompt: 'Tap what is wrong.',
				segments: [
					{ text: 'He asked politely.' },
					{ text: 'He kept staring.', is_issue: true },
				],
			},
			{ correct: false, picked: [0] }
		)
		expect(wrapper.text()).toContain('None of these was the issue')
		expect(wrapper.text()).not.toContain('Green ones')
	})
})
