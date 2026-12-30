import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import LessonContent from '@/components/LessonContent.vue'

describe('links in a markdown lesson', () => {
	it.each([
		['www.example.com', 'http://www.example.com'],
		['example.com/page', 'http://example.com/page'],
		['https://example.com', 'https://example.com'],
	])('links %s', (text, href) => {
		const lesson = mount(LessonContent, {
			props: { content: `See ${text} for more` },
			global: { directives: { safeHtml: (el, { value }) => (el.innerHTML = value) } },
		})

		expect(lesson.get('a').attributes('href')).toBe(href)
	})
})
