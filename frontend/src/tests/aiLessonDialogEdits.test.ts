/**
 * From the Plan tab's Change dialog an author sets how many questions a check gives each learner.
 */
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const calls = vi.hoisted(() => [] as [string, any][])
const replies = vi.hoisted(() => ({} as Record<string, any>))
const toasts = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), info: vi.fn() }))

vi.mock('frappe-ui', () => ({
	call: vi.fn(async (method: string, args: any) => {
		calls.push([method, args])
		return replies[method] ?? { name: 'course' }
	}),
	toast: toasts,
	LoadingIndicator: { template: '<span />' },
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

	it('writes the questions again only after the author confirms', async () => {
		vi.useFakeTimers()
		replies['lms.lms.ai.api.rewrite_check_questions'] = 'S1'
		replies['lms.lms.ai.api.check_questions_state'] = { running: false, error: null }
		const rewritten = vi.fn()
		window.addEventListener('lms:check-rewritten', rewritten)
		const wrapper = mountDialog()
		calls.length = 0

		await buttonNamed(wrapper, 'Write them again').trigger('click')
		expect(calls).toEqual([])
		expect(wrapper.text()).toContain('This replaces all 16 questions.')

		await buttonNamed(wrapper, 'Replace them').trigger('click')
		await flushPromises()
		expect(calls[0]).toEqual([
			'lms.lms.ai.api.rewrite_check_questions',
			{ lesson: 'L3' },
		])
		// A toast says it has started and how long it takes, and stays long enough to read.
		expect(toasts.info).toHaveBeenCalledWith(
			'Writing new questions',
			expect.objectContaining({ duration: 6000 })
		)
		expect(wrapper.text()).toContain('Writing new questions')

		// Closing the dialog does not stop it: the questions still arrive, with a toast.
		wrapper.unmount()
		await vi.advanceTimersByTimeAsync(2000)
		await flushPromises()
		expect(toasts.success).toHaveBeenCalledWith(
			'New questions are ready',
			expect.objectContaining({ duration: 6000 })
		)
		expect(rewritten).toHaveBeenCalledTimes(1)
		expect(rewritten.mock.calls[0][0].detail).toEqual({ course: 'posh', lesson: 'L3' })
		window.removeEventListener('lms:check-rewritten', rewritten)
		vi.useRealTimers()
	})

	it('says why when no questions came through', async () => {
		Object.values(toasts).forEach((mock) => mock.mockClear())
		vi.useFakeTimers()
		replies['lms.lms.ai.api.check_questions_state'] = {
			running: false,
			error: 'No questions came through. Try again.',
		}
		const wrapper = mountDialog()
		await buttonNamed(wrapper, 'Write them again').trigger('click')
		await buttonNamed(wrapper, 'Replace them').trigger('click')
		await flushPromises()
		await vi.advanceTimersByTimeAsync(2000)
		await flushPromises()
		expect(toasts.error).toHaveBeenCalledWith('No questions came through. Try again.')
		expect(toasts.success).not.toHaveBeenCalledWith('New questions are ready', expect.anything())
		expect(wrapper.text()).toContain('Want different questions?')
		vi.useRealTimers()
	})
})
