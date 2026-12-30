/**
 * When the server refuses to draft the plan, the author reads its reason, not the
 * method path that frappe-ui puts in the error's `message`.
 */
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const REASON = 'AI is not connected yet. Open Home and connect an AI provider.'

const toastError = vi.hoisted(() => vi.fn())

vi.mock('frappe-ui', () => ({
	call: vi.fn(async (method: string) => {
		if (method.endsWith('get_ai_course'))
			return { title: 'POSH', sources: [], files: {}, ai_goal: 'Everyone knows the policy' }
		if (method.endsWith('draft_plan')) {
			// The shape frappe-ui's call() rejects with on a server exception.
			throw Object.assign(
				new Error('/api/method/lms.lms.ai.api.draft_plan ValidationError'),
				{ exc_type: 'ValidationError', messages: [REASON] }
			)
		}
	}),
	toast: { error: toastError },
	Button: { template: '<button @click="$emit(\'click\')"><slot /></button>' },
	FormControl: {
		props: ['modelValue'],
		template: '<textarea class="goal" :value="modelValue" />',
	},
	LoadingIndicator: { template: '<span />' },
}))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('@/components/Courses/AddMaterialMenu.vue', () => ({
	default: { template: '<div />' },
}))
vi.mock('@/components/Courses/MaterialList.vue', () => ({
	default: { template: '<div />' },
}))

import NewAICourse from '@/components/Courses/NewAICourse.vue'

describe('Draft the plan', () => {
	it("shows the server's reason when drafting is refused", async () => {
		const wrapper = mount(NewAICourse, {
			props: { course: 'posh', pendingFile: null },
			global: { mocks: { __: (text: string) => text } },
		})
		await flushPromises()

		const draft = wrapper.findAll('button').find((b) => b.text() === 'Draft the plan')
		await draft!.trigger('click')
		await flushPromises()

		expect(toastError).toHaveBeenCalledWith(REASON)
	})
})
