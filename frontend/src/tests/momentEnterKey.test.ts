// Guards Enter doing nothing after a learner clicked an option: the clicked option keeps focus.
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import ChooseMoment from '@/components/AI/moments/ChooseMoment.vue'
import SpotMoment from '@/components/AI/moments/SpotMoment.vue'
import FillMoment from '@/components/AI/moments/FillMoment.vue'
import ReplyMoment from '@/components/AI/moments/ReplyMoment.vue'

const moment = {
	kind: 'choose',
	idea: 0,
	prompt: 'What does the engineer do first?',
	options: [
		{ text: 'Confirm the documented permission', correct: true, why: 'Consent first.' },
		{ text: 'Download the backup now', correct: false },
		{ text: 'Copy only the table you need', correct: false },
	],
}

const mountChoose = () =>
	mount(ChooseMoment, {
		props: { moment, active: true },
		attachTo: document.body,
		global: { mocks: { __: (globalThis as any).__ } },
	})

const pressEnter = (target: Element) => {
	const event = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
	target.dispatchEvent(event)
	return event
}

describe('Enter on an exercise', () => {
	it('checks the answer when focus is on the clicked option', async () => {
		const wrapper = mountChoose()
		const option = wrapper.findAll('[data-moment-option]')[0]
		await option.trigger('click')
		;(option.element as HTMLElement).focus()

		expect(pressEnter(option.element).defaultPrevented).toBe(true)
		expect(wrapper.emitted('answer')).toHaveLength(1)
		wrapper.unmount()
	})

	// Guards a keyboard learner who tabs to another option: Enter picks it, never checks the old one.
	it('leaves Enter on an option that is not picked to pick it', async () => {
		const wrapper = mountChoose()
		const options = wrapper.findAll('[data-moment-option]')
		await options[0].trigger('click')
		;(options[2].element as HTMLElement).focus()

		// Not prevented, so the browser still turns Enter into a click that picks it.
		expect(pressEnter(options[2].element).defaultPrevented).toBe(false)
		expect(wrapper.emitted('answer')).toBeUndefined()
		wrapper.unmount()
	})

	it('leaves Enter on other buttons alone', async () => {
		const wrapper = mountChoose()
		await wrapper.findAll('[data-moment-option]')[0].trigger('click')
		const other = document.createElement('button')
		document.body.appendChild(other)
		pressEnter(other)

		expect(wrapper.emitted('answer')).toBeUndefined()
		other.remove()
		wrapper.unmount()
	})
})

// Guards Enter taking a mark off in Spot it, when the hint says Enter checks.
describe('Enter on Spot it', () => {
	const spot = {
		kind: 'spot',
		idea: 0,
		prompt: 'Tap what crosses the line.',
		segments: [
			{ text: 'Can you send the report by Friday?', is_issue: false },
			{ text: 'Wear that dress again tomorrow, it suits you.', is_issue: true },
		],
	}

	it('checks the answer when focus is on a line they marked', async () => {
		const wrapper = mount(SpotMoment, {
			props: { moment: spot, active: true },
			attachTo: document.body,
			global: { mocks: { __: (globalThis as any).__ } },
		})
		const line = wrapper.findAll('[data-moment-option]')[1]
		await line.trigger('click')
		;(line.element as HTMLElement).focus()

		expect(pressEnter(line.element).defaultPrevented).toBe(true)
		expect(wrapper.emitted('answer')).toHaveLength(1)
		wrapper.unmount()
	})
})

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

describe('answering a fill or reply exercise', () => {
	const fill = {
		kind: 'fill',
		idea: 2,
		prompt: 'Complete the rule',
		text: 'A complaint goes to the IC within ___ of the incident, in ___.',
		answers: ['three months', 'writing'],
		extra_pieces: ['one month'],
	}

	it('replaces the last piece placed once every blank is full', async () => {
		const wrapper = mountWith(FillMoment, {
			...fill,
			text: 'A complaint should be made within ___ of the incident.',
			answers: ['three months'],
			extra_pieces: ['six months', 'one month'],
		})
		await buttons(wrapper, 'six months').at(-1).trigger('click')
		await buttons(wrapper, 'three months').at(-1).trigger('click')
		await buttons(wrapper, 'Check')[0].trigger('click')
		expect(answer(wrapper).filled).toEqual(['three months'])
	})

	it('leaves full blanks alone when there are several', async () => {
		const wrapper = mountWith(FillMoment, fill)
		await buttons(wrapper, 'one month').at(-1).trigger('click')
		await buttons(wrapper, 'writing').at(-1).trigger('click')
		await buttons(wrapper, 'three months').at(-1).trigger('click')
		await buttons(wrapper, 'Check')[0].trigger('click')
		expect(answer(wrapper).filled).toEqual(['one month', 'writing'])
	})

	it('sends a short reply of a word or two', async () => {
		const wrapper = mountWith(ReplyMoment, {
			kind: 'reply',
			idea: 0,
			prompt: 'Quilla asks you this in the corridor. What do you say?',
			message: 'Who complained about Tavish? Everyone is talking.',
			cast: 'quilla',
			criteria: ['Keeps the names private'],
		})
		await wrapper.find('textarea').setValue('Ask the IC')
		await buttons(wrapper, 'Send')[0].trigger('click')
		expect(answer(wrapper).their_words).toBe('Ask the IC')
	})
})
