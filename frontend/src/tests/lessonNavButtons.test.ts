// Guards a quiz in a lesson losing Back to course: a lesson block is its own Vue app with no
// router, so its buttons ask the page to navigate instead of rendering a router link.
// Added on feat/check-redesign with the lesson buttons on the quiz result.
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import LessonNavButtons from '@/components/LessonNavButtons.vue'

const mountButtons = (props: Record<string, unknown>) =>
	mount(LessonNavButtons, {
		props: { courseName: 'posh', routeless: true, ...props },
		global: { mocks: { __: (s: string) => s } },
	})

describe('LessonNavButtons in a lesson block', () => {
	it.each([
		['first lesson', { hasPrev: false, hasNext: true }],
		['last lesson', { hasPrev: true, hasNext: false }],
	])('renders Back to course in the %s and asks the page to go', async (_, props) => {
		const wrapper = mountButtons(props)
		const back = wrapper.get('[data-testid="back-to-course"]')
		expect(back.text()).toContain('Back to course')
		await back.trigger('click')
		expect(wrapper.emitted('course')).toHaveLength(1)
	})

	it('switches lessons with Previous and Next', async () => {
		const wrapper = mountButtons({ hasPrev: true, hasNext: true })
		const buttons = wrapper.findAll('button')
		await buttons.find((b) => b.text() === 'Previous')!.trigger('click')
		await buttons.find((b) => b.text() === 'Next')!.trigger('click')
		expect(wrapper.emitted('switch')).toEqual([['prev'], ['next']])
	})
})
