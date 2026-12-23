/**
 * When the server refuses to draft the plan, the author reads its reason, not the
 * method path that frappe-ui puts in the error's `message`.
 */
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const REASON = 'AI is not connected yet. Open Home and connect an AI provider.'

const toastError = vi.hoisted(() => vi.fn())

vi.mock('frappe-ui', () => ({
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
import { installFrappe, message, methodOf } from './helpers/frappe'

describe('Draft the plan', () => {
	it("shows the server's reason when drafting is refused", async () => {
		installFrappe((req) =>
			methodOf(req).endsWith('draft_plan')
				? {
						status: 417,
						data: {
							_server_messages: JSON.stringify([
								JSON.stringify({ message: REASON }),
							]),
						},
				  }
				: message({
						title: 'POSH',
						sources: [],
						files: {},
						ai_goal: 'Everyone knows the policy',
				  })
		)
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
