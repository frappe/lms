/**
 * A lesson with Lumi's key ideas in its Change dialog: all listed, the open one beside them, and
 * more drafted by Lumi on request, as ordinary key ideas saved with the lesson.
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
		props: ['modelValue', 'label'],
		emits: ['update:modelValue'],
		template:
			'<label>{{ label }}<input :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" /></label>',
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

const openLabel = (wrapper: any) =>
	wrapper.findAll('label').find((l: any) => l.text().startsWith('Key idea'))

const named = (wrapper: any, name: string) =>
	wrapper.findAll('button').find((b: any) => b.text() === name)

describe('Key ideas in the Change dialog', () => {
	it('lists every key idea and opens the first', () => {
		const wrapper = mountEditor()
		expect(wrapper.findAll('li')).toHaveLength(4)
		expect(openLabel(wrapper).text()).toBe('Key idea 1')
		expect(openLabel(wrapper).find('input').element.value).toBe('Idea 1')
	})

	it('opens a key idea from the list, and a new one as soon as it is added', async () => {
		const wrapper = mountEditor()
		await wrapper.findAll('li button')[2].trigger('click')
		expect(openLabel(wrapper).text()).toBe('Key idea 3')
		await named(wrapper, 'Add').trigger('click')
		expect(wrapper.findAll('li')).toHaveLength(5)
		expect(openLabel(wrapper).text()).toBe('Key idea 5')
	})

	it('opens the one below a removed key idea, or the one above the last', async () => {
		const points = ideas(4)
		const wrapper = mountEditor(points)
		await wrapper.findAll('li button')[1].trigger('click')
		await wrapper.find('[aria-label="Remove key idea 2"]').trigger('click')
		expect(points.map((p) => p.heading)).toEqual(['Idea 1', 'Idea 3', 'Idea 4'])
		expect(openLabel(wrapper).find('input').element.value).toBe('Idea 3')
		// Three is the least a lesson has.
		expect(wrapper.find('[aria-label="Remove key idea 2"]').attributes('disabled')).toBeDefined()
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
		expect(openLabel(wrapper).text()).toBe('Key idea 5')
		vi.useRealTimers()
	})

	it('offers no more once the lesson holds twelve', () => {
		const wrapper = mountEditor(ideas(12))
		expect(named(wrapper, 'Suggest more').attributes('disabled')).toBeDefined()
		expect(named(wrapper, 'Add').attributes('disabled')).toBeDefined()
	})
})
