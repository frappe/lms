/**
 * A lesson with Lumi's key ideas, changed where they are listed: titles in the rows, each one's
 * notes under it when opened, and more drafted by Lumi on request.
 */
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const calls = vi.hoisted(() => [] as [string, any][])
const replies = vi.hoisted(() => ({} as Record<string, any>))

vi.mock('frappe-ui', () => ({
	call: vi.fn(async (method: string, args: any) => {
		calls.push([method, args])
		return replies[method]
	}),
	toast: { error: vi.fn() },
	Tooltip: { template: '<span><slot /></span>' },
	Button: {
		props: ['label', 'disabled', 'ariaLabel'],
		emits: ['click'],
		template:
			'<button :disabled="disabled" :aria-label="ariaLabel" @click="$emit(\'click\')">{{ label }}</button>',
	},
	FormControl: {
		props: ['modelValue', 'ariaLabel'],
		emits: ['update:modelValue'],
		template:
			'<textarea :aria-label="ariaLabel" :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />',
	},
}))

import KeyIdeasEditor from '@/components/Courses/KeyIdeasEditor.vue'

const ideas = (count: number) =>
	Array.from({ length: count }, (_, i) => ({ heading: `Idea ${i + 1}`, body: `Body ${i + 1}` }))

const mountEditor = (points = ideas(4)) =>
	mount(KeyIdeasEditor, {
		props: { lesson: 'L1', points },
		global: { mocks: { __: (globalThis as any).__ } },
	})

const named = (wrapper: any, name: string) =>
	wrapper.findAll('button').find((b: any) => b.text() === name)

const openNotes = (wrapper: any) =>
	wrapper.findAll('textarea').map((t: any) => t.attributes('aria-label'))

describe('Key ideas, changed in place', () => {
	it('lists every title to change, with the notes closed', async () => {
		const points = ideas(4)
		const wrapper = mountEditor(points)
		const titles = wrapper.findAll('input')
		expect(titles.map((t: any) => t.element.value)).toEqual(['Idea 1', 'Idea 2', 'Idea 3', 'Idea 4'])
		expect(openNotes(wrapper)).toEqual([])

		await titles[1].setValue('Unwelcome is enough')
		expect(points[1].heading).toBe('Unwelcome is enough')
	})

	it('opens the notes of each key idea on its own, and changes them', async () => {
		const points = ideas(4)
		const wrapper = mountEditor(points)
		await wrapper.find('[aria-label="Show notes for key idea 3"]').trigger('click')
		expect(openNotes(wrapper)).toEqual(['Notes for key idea 3'])
		await wrapper.find('textarea').setValue('Intent does not matter.')
		expect(points[2].body).toBe('Intent does not matter.')

		await wrapper.find('[aria-label="Hide notes for key idea 3"]').trigger('click')
		expect(openNotes(wrapper)).toEqual([])
	})

	it('opens a new key idea, and keeps open notes with their idea when one above goes', async () => {
		const points = ideas(4)
		const wrapper = mountEditor(points)
		await wrapper.find('[aria-label="Show notes for key idea 3"]').trigger('click')
		await wrapper.find('[aria-label="Remove key idea 1"]').trigger('click')
		expect(points.map((p) => p.heading)).toEqual(['Idea 2', 'Idea 3', 'Idea 4'])
		expect(openNotes(wrapper)).toEqual(['Notes for key idea 2'])
		// Three is the least a lesson has.
		expect(wrapper.find('[aria-label="Remove key idea 1"]').attributes('disabled')).toBeDefined()

		await named(wrapper, 'Add key idea').trigger('click')
		expect(wrapper.findAll('li')).toHaveLength(4)
		expect(openNotes(wrapper)).toContain('Notes for key idea 4')
	})

	it('adds what Lumi suggests at the end and opens the first of them', async () => {
		vi.useFakeTimers()
		replies['lms.lms.ai.api.suggest_key_ideas'] = 'S1'
		replies['lms.lms.ai.api.key_ideas_state'] = {
			running: false,
			error: null,
			ideas: [
				{ heading: 'Appeal a decision', body: 'Within 90 days.' },
				{ heading: 'Conciliation', body: 'Only on request.' },
			],
		}
		const points = ideas(4)
		const wrapper = mountEditor(points)
		await named(wrapper, 'Suggest more').trigger('click')
		await vi.advanceTimersByTimeAsync(1500)
		await flushPromises()
		expect(calls[0]).toEqual([
			'lms.lms.ai.api.suggest_key_ideas',
			{ lesson: 'L1', points: ideas(4) },
		])
		expect(points.map((p) => p.heading).slice(4)).toEqual(['Appeal a decision', 'Conciliation'])
		expect(openNotes(wrapper)).toEqual(['Notes for key idea 5'])
		vi.useRealTimers()
	})

	it('offers no more once the lesson holds twelve', () => {
		const wrapper = mountEditor(ideas(12))
		expect(named(wrapper, 'Suggest more').attributes('disabled')).toBeDefined()
		expect(named(wrapper, 'Add key idea').attributes('disabled')).toBeDefined()
		expect(wrapper.text()).toContain('A lesson holds at most 12')
	})
})
