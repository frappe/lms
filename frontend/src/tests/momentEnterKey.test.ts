// Guards Enter doing nothing after a learner clicked an option: the clicked option keeps focus.
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import ChooseMoment from '@/components/AI/moments/ChooseMoment.vue'
import SpotMoment from '@/components/AI/moments/SpotMoment.vue'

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
