/**
 * From the Plan tab's Change dialog an author sets how many questions a check gives each learner,
 * and removes a lesson after confirming.
 */
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const calls = vi.hoisted(() => [] as [string, any][])
const dialogs = vi.hoisted(() => [] as any[])

vi.mock('frappe-ui', () => ({
	call: vi.fn(async (method: string, args: any) => {
		calls.push([method, args])
		return { name: 'course' }
	}),
	toast: { error: vi.fn() },
	Button: {
		props: ['label', 'disabled'],
		emits: ['click'],
		template:
			'<button :disabled="disabled" @click="$emit(\'click\')">{{ label }}<slot /></button>',
	},
	FormControl: {
		props: ['modelValue', 'label', 'description'],
		emits: ['update:modelValue'],
		template:
			'<label>{{ label }} {{ description }}<input :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" /></label>',
	},
}))
vi.mock('@/components/FormShell.vue', () => ({
	default: { template: '<div><slot /><slot name="actions" /></div>' },
}))
vi.mock('@/components/HeaderButton.vue', () => ({
	default: {
		props: ['label', 'disabled'],
		emits: ['click'],
		template: '<button :disabled="disabled" @click="$emit(\'click\')">{{ label }}</button>',
	},
}))
vi.mock('@/utils/dialogs', () => ({
	createDialog: (options: any) => dialogs.push(options),
}))

import AILessonDialog from '@/components/Courses/AILessonDialog.vue'

const check = {
	name: 'L3',
	title: 'Complaint cycle check',
	kind: 'quiz',
	course: 'posh',
	quiz: { name: 'Q1', questions: 5, bank: 16 },
}

const mountDialog = (lesson: Record<string, any> = check) =>
	mount(AILessonDialog, {
		props: { lesson },
		global: {
			mocks: { __: (globalThis as any).__ },
			stubs: { 'router-link': { template: '<a><slot /></a>' } },
		},
	})

const buttonNamed = (wrapper: any, name: string) =>
	wrapper.findAll('button').find((b: any) => b.text() === name)

describe('Change dialog on the Plan tab', () => {
	it('saves how many questions each learner gets, out of the bank', async () => {
		const wrapper = mountDialog()
		expect(wrapper.text()).toContain('Out of 16 in the bank')
		await wrapper.find('input[value="5"]').setValue('10')
		await buttonNamed(wrapper, 'Save').trigger('click')
		await flushPromises()
		expect(calls.at(-1)).toEqual([
			'lms.lms.ai.api.save_ai_check',
			{ lesson: 'L3', title: 'Complaint cycle check', questions: 10 },
		])
	})

	it('will not save more questions than the bank holds', async () => {
		const wrapper = mountDialog()
		await wrapper.find('input[value="5"]').setValue('17')
		expect(buttonNamed(wrapper, 'Save').attributes('disabled')).toBeDefined()
	})

	it('removes the lesson only once the author confirms', async () => {
		calls.length = 0
		const wrapper = mountDialog()
		await buttonNamed(wrapper, 'Remove lesson').trigger('click')
		expect(calls).toEqual([])
		await dialogs.at(-1).actions[0].onClick({ close: () => {} })
		await flushPromises()
		expect(calls).toEqual([['lms.lms.ai.api.remove_ai_lesson', { lesson: 'L3' }]])
		expect(wrapper.emitted('saved')).toHaveLength(1)
	})
})
