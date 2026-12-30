/**
 * In a lesson with Lumi the learner reads the key ideas at any point: each opens on its notes,
 * with the material it comes from linked as Lumi's citations are.
 */
import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'

vi.mock('@/components/AI/CitationPreview.vue', () => ({ default: { template: '<span />' } }))

import KeyIdeas from '@/components/AI/KeyIdeas.vue'
import { sourceLinkFor } from '@/utils/lessonChat'

const ideas = [
	{
		idea: 0,
		heading: 'It covers wherever and whoever',
		body: 'The workplace is not only the office.',
		source: 'POSH · p.3, Old handbook, Posh Full Form',
		confirmed: true,
		taught: true,
	},
	{ idea: 1, heading: 'Know the Internal Committee', body: '', confirmed: false, taught: false },
]

const mountIdeas = () =>
	mount(KeyIdeas, {
		props: { ideas },
		global: {
			mocks: { __: (globalThis as any).__ },
			provide: { sourceLink: sourceLinkFor('posh', ['POSH', 'Posh Full Form']) },
		},
	})

describe('key ideas a learner reads in the lesson', () => {
	it('lists every idea with its notes closed', () => {
		const wrapper = mountIdeas()
		expect(wrapper.findAll('li')).toHaveLength(2)
		expect(wrapper.text()).toContain('Know the Internal Committee')
		expect(wrapper.text()).not.toContain('The workplace is not only the office.')
	})

	it('opens an idea on its notes, linked to the material the course still has', async () => {
		const wrapper = mountIdeas()
		const first = wrapper.findAll('li')[0].find('button')
		await first.trigger('click')
		expect(first.attributes('aria-expanded')).toBe('true')
		expect(wrapper.text()).toContain('The workplace is not only the office.')
		const links = wrapper.findAll('a')
		expect(links.map((a) => a.text())).toEqual(['POSH, page 3', 'Posh Full Form'])
		expect(links[0].attributes('href')).toBe(
			'/api/method/lms.lms.ai.api.source_file?document=POSH&course=posh#page=3'
		)
		// A source the course no longer has is left out, not shown as a dead link.
		expect(wrapper.text()).not.toContain('Old handbook')
	})

	it('offers nothing to open for an idea without notes', () => {
		const wrapper = mountIdeas()
		expect(wrapper.findAll('li')[1].find('.lucide-chevron-down').exists()).toBe(false)
	})
})
