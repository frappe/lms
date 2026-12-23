/**
 * The new AI course page offers goals drafted from the material: on its own when the
 * material comes first, and from a link once the author has started typing.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

const state = vi.hoisted(() => ({
	calls: [] as string[],
	goal: '',
	sources: [] as { status: string }[],
	failures: 0,
}))

vi.mock('frappe-ui', () => ({
	call: vi.fn(async (method: string) => {
		state.calls.push(method)
		if (method.endsWith('get_ai_course'))
			return {
				title: 'POSH Refresher 2026',
				sources: state.sources,
				files: {},
				ai_goal: state.goal,
			}
		if (method.endsWith('suggest_outcome')) return 'S1'
		if (method.endsWith('outcome_state') && state.failures > 0) {
			state.failures -= 1
			return { running: false, options: [], error: 'No suggestion came through.' }
		}
		if (method.endsWith('outcome_state'))
			return {
				running: false,
				options: [
					{ label: 'Report it', outcome: 'Everyone knows how to raise a complaint' },
				],
				error: '',
			}
	}),
	toast: { error: vi.fn() },
	Button: { template: '<button><slot /></button>' },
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

const mountPage = async () => {
	vi.useFakeTimers()
	const wrapper = mount(NewAICourse, {
		props: { course: 'posh', pendingFile: null },
		global: { mocks: { __: (text: string) => text } },
	})
	await flushPromises()
	return wrapper
}

const settle = async () => {
	await vi.advanceTimersByTimeAsync(2000)
	await flushPromises()
}

afterEach(() => {
	vi.useRealTimers()
	state.calls = []
	state.failures = 0
})

describe('Suggest from my material', () => {
	it('offers it once the author has typed, and keeps what they typed', async () => {
		state.sources = [{ status: 'Ready' }]
		state.goal = 'Everyone knows the policy'
		const wrapper = await mountPage()
		const link = wrapper
			.findAll('button')
			.find((b) => b.text() === 'Suggest from my material')
		expect(link).toBeDefined()

		await link!.trigger('click')
		await settle()
		expect(state.calls).toContain('lms.lms.ai.api.suggest_outcome')
		expect(wrapper.text()).toContain('Everyone knows how to raise a complaint')

		const own = wrapper.findAll('button').find((b) => b.text() === 'Write your own')
		await own!.trigger('click')
		expect(
			(wrapper.find('textarea.goal').element as HTMLTextAreaElement).value
		).toBe('Everyone knows the policy')
	})

	it('is not offered without material', async () => {
		state.sources = []
		state.goal = 'Everyone knows the policy'
		const wrapper = await mountPage()
		expect(wrapper.text()).not.toContain('Suggest from my material')
		expect(wrapper.text()).toContain('Say who it is for, and what good looks like')
	})
})

describe('When suggestions fail or are picked', () => {
	it('offers Try again after a failure, and it asks again', async () => {
		state.sources = [{ status: 'Ready' }]
		state.goal = ''
		state.failures = 1
		const wrapper = await mountPage()
		await settle()
		expect(wrapper.text()).toContain('No suggestion came through.')
		const retry = wrapper.find('[data-testid="retry-suggestions"]')
		expect(retry.exists()).toBe(true)

		await retry.trigger('click')
		await settle()
		const asked = state.calls.filter((c) => c.endsWith('suggest_outcome'))
		expect(asked).toHaveLength(2)
		expect(wrapper.text()).toContain('Everyone knows how to raise a complaint')
		expect(wrapper.find('[data-testid="retry-suggestions"]').exists()).toBe(false)
	})

	it('goes back to the suggestions from a picked goal', async () => {
		state.sources = [{ status: 'Ready' }]
		state.goal = ''
		const wrapper = await mountPage()
		await settle()
		const option = wrapper
			.findAll('button')
			.find((b) => b.text().includes('Everyone knows how to raise a complaint'))
		await option!.trigger('click')
		expect(wrapper.find('textarea.goal').exists()).toBe(true)
		expect(wrapper.text()).not.toContain('Suggest from my material')

		await wrapper.find('[data-testid="back-to-suggestions"]').trigger('click')
		expect(wrapper.find('textarea.goal').exists()).toBe(false)
		expect(wrapper.text()).toContain('Drafted from your material')
		expect(state.calls.filter((c) => c.endsWith('suggest_outcome'))).toHaveLength(1)
	})

	it('shows no Back button when nothing was suggested', async () => {
		state.sources = [{ status: 'Ready' }]
		state.goal = 'Everyone knows the policy'
		const wrapper = await mountPage()
		expect(wrapper.find('[data-testid="back-to-suggestions"]').exists()).toBe(false)
	})
})
