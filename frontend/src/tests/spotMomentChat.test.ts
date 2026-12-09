// Spot it shows as a chat thread when its parts are chat messages one cast member sent, and
// keeps its grid for a scene or a document. A missed message is never marked after the check.
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import SpotMoment from '@/components/AI/moments/SpotMoment.vue'

const segments = [
	{ text: 'Nice demo today.', is_issue: false },
	{ text: 'Come to my place and you get the lead.', is_issue: true },
	{ text: 'Say no and it goes to someone else.', is_issue: true },
]

const mountSpot = (moment: Record<string, unknown>, result?: Record<string, unknown>) =>
	mount(SpotMoment, {
		props: { moment: { kind: 'spot', prompt: 'Tap what crosses the line.', segments, ...moment }, result },
		global: {
			mocks: { __: (globalThis as any).__ },
			stubs: { CharacterAvatar: true },
		},
	})

describe('spot it as a chat', () => {
	it('shows a thread from the cast member, with where it was sent', () => {
		const wrapper = mountSpot({ cast: 'fenwick', channel: 'Team chat' })
		const chat = wrapper.get('[data-testid="spot-chat"]')
		expect(chat.text()).toContain('Fenwick')
		expect(chat.text()).toContain('Team chat')
		expect(chat.findAll('button')).toHaveLength(3)
	})

	it('keeps the grid for a scene with no sender, or a name that is not in the cast', () => {
		expect(mountSpot({}).find('[data-testid="spot-chat"]').exists()).toBe(false)
		expect(mountSpot({ cast: 'Rustam' }).find('[data-testid="spot-chat"]').exists()).toBe(false)
	})

	it('flags a tapped message and sends the same answer as the grid', async () => {
		const wrapper = mountSpot({ cast: 'fenwick' })
		const bubbles = wrapper.get('[data-testid="spot-chat"]').findAll('button')
		await bubbles[1].trigger('click')
		expect(bubbles[1].attributes('aria-pressed')).toBe('true')
		expect(bubbles[1].find('.lucide-flag').exists()).toBe(true)
		await wrapper.findAll('button').at(-1)!.trigger('click')
		expect(wrapper.emitted('answer')![0][0]).toMatchObject({
			correct: false,
			picked: [1],
			summary: { missed: ['Say no and it goes to someone else.'], marked_but_fine: [] },
		})
	})

	it('leaves a missed message unmarked after the check', () => {
		const wrapper = mountSpot({ cast: 'fenwick' }, { correct: false, picked: [1] })
		const bubbles = wrapper.get('[data-testid="spot-chat"]').findAll('button')
		expect(bubbles[1].classes().join(' ')).toContain('green')
		expect(bubbles[2].classes().join(' ')).not.toMatch(/green|red|amber/)
		expect(bubbles[2].find('[class*="lucide"]').exists()).toBe(false)
	})
})
