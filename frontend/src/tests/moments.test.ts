import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import SortMoment from '@/components/AI/moments/SortMoment.vue'
import MatchMoment from '@/components/AI/moments/MatchMoment.vue'
import FillMoment from '@/components/AI/moments/FillMoment.vue'
import BuildMoment from '@/components/AI/moments/BuildMoment.vue'
import ReplyMoment from '@/components/AI/moments/ReplyMoment.vue'
import MomentBlock from '@/components/AI/moments/MomentBlock.vue'

const mountWith = (component: any, moment: Record<string, unknown>) =>
	mount(component, {
		props: { moment, id: 'm1' },
		global: {
			stubs: { CharacterAvatar: { template: '<span />' } },
			mocks: { __: (globalThis as any).__ },
		},
	})

const buttons = (wrapper: any, text: string) =>
	wrapper.findAll('button').filter((b: any) => b.text() === text)

const answer = (wrapper: any) => wrapper.emitted('answer')?.[0]?.[0] as any

describe('sort moment', () => {
	const moment = {
		kind: 'sort',
		idea: 0,
		prompt: 'Where does each one go?',
		buckets: ['Report to the IC', 'Handle with your manager'],
		items: [
			{ text: 'A colleague keeps commenting on your clothes', bucket: 0 },
			{ text: 'Your shift was changed without notice', bucket: 1 },
		],
	}

	it('checks only once every item has a bucket and names what was misplaced', async () => {
		const wrapper = mountWith(SortMoment, moment)
		const check = buttons(wrapper, 'Check')[0]
		expect(check.attributes('disabled')).toBeDefined()

		await buttons(wrapper, 'Report to the IC')[0].trigger('click')
		await buttons(wrapper, 'Report to the IC')[1].trigger('click')
		expect(check.attributes('disabled')).toBeUndefined()
		await check.trigger('click')

		const result = answer(wrapper)
		expect(result.correct).toBe(false)
		expect(result.summary.wrong).toEqual([
			{
				item: 'Your shift was changed without notice',
				theirs: 'Report to the IC',
				right: 'Handle with your manager',
			},
		])
	})
})

describe('match moment', () => {
	const moment = {
		kind: 'match',
		idea: 1,
		prompt: 'Who has how long?',
		pairs: [
			{ left: 'The employer acts', right: 'One month' },
			{ left: 'Either side appeals', right: '90 days' },
		],
	}

	it('fills the tapped row, then the next empty one, and reports the wrong pair', async () => {
		const wrapper = mountWith(MatchMoment, moment)
		await buttons(wrapper, '90 days')[0].trigger('click')
		await buttons(wrapper, 'One month')[0].trigger('click')
		await buttons(wrapper, 'Check')[0].trigger('click')

		const result = answer(wrapper)
		expect(result.correct).toBe(false)
		expect(result.matched).toEqual(['90 days', 'One month'])
		expect(result.summary.wrong).toHaveLength(2)
	})
})

describe('match moment with a repeated right side', () => {
	it('spends chips by position, so both rows can take the same answer', async () => {
		const wrapper = mountWith(MatchMoment, {
			kind: 'match',
			idea: 1,
			prompt: 'How long?',
			pairs: [
				{ left: 'Employer acts', right: 'One month' },
				{ left: 'IC replies', right: 'One month' },
			],
		})
		const chips = buttons(wrapper, 'One month')
		expect(chips).toHaveLength(2)
		await chips[0].trigger('click')
		await chips[1].trigger('click')
		await buttons(wrapper, 'Check')[0].trigger('click')
		expect(answer(wrapper).correct).toBe(true)
	})
})

describe('fill moment', () => {
	const moment = {
		kind: 'fill',
		idea: 2,
		prompt: 'Complete the rule',
		text: 'A complaint goes to the IC within ___ of the incident, in ___.',
		answers: ['three months', 'writing'],
		extra_pieces: ['one month'],
	}

	it('shows one chip per blank and fills them in order', async () => {
		const wrapper = mountWith(FillMoment, moment)
		expect(wrapper.text()).toContain('A complaint goes to the IC within')
		await buttons(wrapper, 'three months')[0].trigger('click')
		await buttons(wrapper, 'writing')[0].trigger('click')
		await buttons(wrapper, 'Check')[0].trigger('click')

		const result = answer(wrapper)
		expect(result.correct).toBe(true)
		expect(result.filled).toEqual(['three months', 'writing'])
	})

	// Guards learners stuck on a wrong piece: tapping another one changes the answer.
	it('replaces the last piece placed once every blank is full', async () => {
		const wrapper = mountWith(FillMoment, {
			...moment,
			text: 'A complaint should be made within ___ of the incident.',
			answers: ['three months'],
			extra_pieces: ['six months', 'one month'],
		})
		await buttons(wrapper, 'six months').at(-1).trigger('click')
		await buttons(wrapper, 'three months').at(-1).trigger('click')
		await buttons(wrapper, 'Check')[0].trigger('click')

		expect(answer(wrapper).filled).toEqual(['three months'])
		expect(answer(wrapper).correct).toBe(true)
	})

	// Guards a new piece landing in a blank the learner did not mean to change.
	it('leaves full blanks alone when there are several', async () => {
		const wrapper = mountWith(FillMoment, moment)
		await buttons(wrapper, 'one month').at(-1).trigger('click')
		await buttons(wrapper, 'writing').at(-1).trigger('click')
		await buttons(wrapper, 'three months').at(-1).trigger('click')
		await buttons(wrapper, 'Check')[0].trigger('click')

		expect(answer(wrapper).filled).toEqual(['one month', 'writing'])
	})

	it('offers an answer twice when two blanks share it', async () => {
		const wrapper = mountWith(FillMoment, {
			...moment,
			text: 'Check the ___ and then the ___ again.',
			answers: ['sender', 'sender'],
			extra_pieces: ['sender', 'link'],
		})
		expect(buttons(wrapper, 'sender')).toHaveLength(2)
		await buttons(wrapper, 'sender')[0].trigger('click')
		// The filled blank reads 'sender' too; the tray's second piece is the last one.
		await buttons(wrapper, 'sender').at(-1).trigger('click')
		await buttons(wrapper, 'Check')[0].trigger('click')

		expect(answer(wrapper).correct).toBe(true)
	})
})

describe('build moment', () => {
	it('offers an answer twice when two steps share it', async () => {
		const wrapper = mountWith(BuildMoment, {
			kind: 'build',
			idea: 1,
			prompt: 'Build the reply',
			slots: [
				{ label: 'First', answer: 'Check the sender' },
				{ label: 'Then', answer: 'Report it' },
				{ label: 'Last', answer: 'Check the sender' },
			],
			extra_pieces: ['Click the link', 'Report it'],
		})
		expect(buttons(wrapper, 'Check the sender')).toHaveLength(2)
		expect(buttons(wrapper, 'Report it')).toHaveLength(1)
		await buttons(wrapper, 'Check the sender')[0].trigger('click')
		await buttons(wrapper, 'Report it')[0].trigger('click')
		await buttons(wrapper, 'Check the sender')[1].trigger('click')
		await buttons(wrapper, 'Check')[0].trigger('click')

		expect(answer(wrapper).correct).toBe(true)
	})
})

describe('reply moment', () => {
	const moment = {
		kind: 'reply',
		idea: 0,
		prompt: 'Quilla asks you this in the corridor. What do you say?',
		message: 'Who complained about Tavish? Everyone is talking.',
		cast: 'quilla',
		criteria: ['Keeps the names private', 'Points her to the IC'],
	}

	it('sends their words without a verdict once there are any', async () => {
		const wrapper = mountWith(ReplyMoment, moment)
		expect(wrapper.text()).toContain('Quilla')
		const send = buttons(wrapper, 'Send')[0]
		expect(send.attributes('disabled')).toBeDefined()

		await wrapper
			.find('textarea')
			.setValue(
				"I can't share that. If you're worried, the IC is the place to go.",
			)
		expect(send.attributes('disabled')).toBeUndefined()
		await send.trigger('click')

		const result = answer(wrapper)
		expect(result.correct).toBeNull()
		expect(result.summary.criteria).toEqual(moment.criteria)
		expect(result.their_words).toContain('the IC is the place')
	})

	// People type little, and the page shows what a good answer covers once they send.
	it('sends a short answer of a word or two', async () => {
		const wrapper = mountWith(ReplyMoment, moment)
		await wrapper.find('textarea').setValue('Ask the IC')
		await buttons(wrapper, 'Send')[0].trigger('click')
		expect(answer(wrapper).their_words).toBe('Ask the IC')
	})

	it('shows a neutral badge in the block while the tutor reads it', () => {
		const wrapper = mount(MomentBlock, {
			props: {
				id: 'm1',
				moment,
				result: { correct: null, their_words: 'x y z' },
			},
			global: {
				stubs: { CharacterAvatar: { template: '<span />' } },
				mocks: { __: (globalThis as any).__ },
			},
		})
		expect(wrapper.text()).toContain('Sent')
		expect(wrapper.text()).not.toContain('Worth a second look')
	})
})
