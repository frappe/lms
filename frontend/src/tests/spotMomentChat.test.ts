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
		props: {
			moment: { kind: 'spot', prompt: 'Tap what crosses the line.', segments, ...moment },
			result,
			active: true,
		},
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

	it('shows a thread from someone outside the cast, under who they are', () => {
		const wrapper = mountSpot({ sender: 'A colleague', channel: 'Direct message' })
		const chat = wrapper.get('[data-testid="spot-chat"]')
		expect(chat.text()).toContain('A colleague')
		expect(chat.text()).toContain('Direct message')
		expect(chat.find('.lucide-user').exists()).toBe(true)
		expect(chat.findAll('button')).toHaveLength(3)
	})

	it('puts a cast reply on the other side of a thread from outside the cast', () => {
		const wrapper = mountSpot({
			sender: 'A colleague',
			segments: [...segments, { text: 'Please keep it to work.', is_issue: false, reply_from: 'odalie' }],
		})
		expect(wrapper.get('[data-testid="spot-reply"]').text()).toContain('Odalie')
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

	// The other person's replies make the thread one conversation. They are read, never tapped.
	describe('with replies from the other person', () => {
		const exchange = [
			{ text: 'Nice demo today.', is_issue: false },
			{ text: 'Thanks, Fenwick.', is_issue: false, reply_from: 'odalie' },
			{ text: 'Come to my place and you get the lead.', is_issue: true },
			{ text: 'I would rather keep this about work.', is_issue: false, reply_from: 'odalie' },
			{ text: 'Only joking, of course.', is_issue: false },
		]

		it('shows them on the other side, with the name, and not as buttons', async () => {
			const wrapper = mountSpot({ cast: 'fenwick', segments: exchange })
			const chat = wrapper.get('[data-testid="spot-chat"]')
			const replies = chat.findAll('[data-testid="spot-reply"]')
			expect(replies).toHaveLength(2)
			expect(replies[0].text()).toContain('Odalie')
			expect(replies[0].find('button').exists()).toBe(false)
			expect(chat.findAll('button')).toHaveLength(3)
			// The number keys count what the sender wrote: 2 is his second message, not the reply.
			document.body.dispatchEvent(new KeyboardEvent('keydown', { key: '2', bubbles: true }))
			await wrapper.vm.$nextTick()
			expect(chat.findAll('button')[1].attributes('aria-pressed')).toBe('true')
			wrapper.unmount()
		})

		it('keeps the answer by the parts the sender wrote', async () => {
			const wrapper = mountSpot({ cast: 'fenwick', segments: exchange })
			await wrapper.get('[data-testid="spot-chat"]').findAll('button')[1].trigger('click')
			await wrapper.findAll('button').at(-1)!.trigger('click')
			expect(wrapper.emitted('answer')![0][0]).toMatchObject({ correct: true, picked: [2] })
		})

		it('treats a reply from the sender, or outside the cast, as an ordinary message', () => {
			const odd = [
				{ text: 'One.', is_issue: false, reply_from: 'fenwick' },
				{ text: 'Two.', is_issue: true, reply_from: 'Rustam' },
			]
			const chat = mountSpot({ cast: 'fenwick', segments: odd }).get('[data-testid="spot-chat"]')
			expect(chat.findAll('[data-testid="spot-reply"]')).toHaveLength(0)
			expect(chat.findAll('button')).toHaveLength(2)
		})
	})

	// A chat reads as one: the learner's own messages on their side, never tapped, and a time
	// wherever the chat picks up.
	it('shows your messages on your side and a time where the chat picks up', async () => {
		const wrapper = mountSpot({
			sender: 'A colleague',
			segments: [
				{ text: 'Release notes are ready.', is_issue: false, time: 'Mon 10:12 AM' },
				{ text: 'Thanks, reading now.', is_issue: false, from_you: true },
				{ text: 'That blue top suits you.', is_issue: true },
				{ text: 'Drink after standup?', is_issue: true, time: 'Tue 9:40 AM' },
				{ text: "Let's keep it to the sprint.", is_issue: false, from_you: true },
			],
		})
		const chat = wrapper.get('[data-testid="spot-chat"]')
		expect(chat.findAll('[data-testid="spot-time"]').map((t) => t.text())).toEqual([
			'Mon 10:12 AM',
			'Tue 9:40 AM',
		])
		const mine = chat.findAll('[data-testid="spot-reply"]')
		expect(mine).toHaveLength(2)
		expect(mine[0].text()).toContain('You')
		const bubbles = chat.findAll('button')
		expect(bubbles).toHaveLength(3)
		await bubbles[1].trigger('click')
		await wrapper.findAll('button').at(-1)!.trigger('click')
		expect(wrapper.emitted('answer')![0][0]).toMatchObject({ picked: [2] })
	})
})
