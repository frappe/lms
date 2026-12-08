import { expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { mount } from '@vue/test-utils'

const { sent } = vi.hoisted(() => ({
	sent: { filters: null as Record<string, unknown> | null },
}))

vi.mock('frappe-ui', () => {
	const resource = () =>
		reactive({
			list: { loading: false },
			update: (options: { filters?: Record<string, unknown> }) => {
				if (options.filters) {
					sent.filters = JSON.parse(JSON.stringify(options.filters))
				}
			},
			reload: () => {},
		})
	return {
		usePageMeta: () => {},
		createListResource: resource,
		createResource: resource,
		Button: { template: '<button />' },
		FormControl: { template: '<input />' },
		TabButtons: { template: '<div />' },
	}
})

vi.mock('@/components/Controls/Select.vue', () => ({
	default: {
		emits: ['update:modelValue'],
		template: `<button @click="$emit('update:modelValue', 'Remote')" />`,
	},
}))
vi.mock('@/components/Controls/Link.vue', () => ({
	default: { template: '<div />' },
}))
vi.mock('@/components/JobCard.vue', () => ({
	default: { template: '<div />' },
}))
vi.mock('@/components/EmptyStateActions.vue', () => ({
	default: { template: '<div />' },
}))
vi.mock('@/components/Layouts/pages/ListPage.vue', () => ({
	default: { template: '<div><slot name="filters" /></div>' },
}))
vi.mock('@/stores/session', () => ({ sessionStore: () => ({ brand: {} }) }))
vi.mock('@/stores/settings', () => ({
	useSettings: () => ({ settings: {} }),
}))

vi.stubGlobal('__', (s: string) => s)

// @ts-expect-error a JS SFC has no generated types (TS7016)
import Jobs from '@/pages/Jobs.vue'

const mountJobs = () =>
	mount(Jobs, {
		global: {
			provide: { $user: { data: null } },
			mocks: { __: (s: string) => s },
			stubs: { 'router-link': true },
		},
	})

it('jobs filters stay when coming back to the page', async () => {
	const wrapper = mountJobs()
	await wrapper.find('[aria-label="Work Mode"]').trigger('click')
	wrapper.unmount()

	mountJobs()
	expect(sent.filters).toEqual({ status: 'Open', work_mode: 'Remote' })
})
