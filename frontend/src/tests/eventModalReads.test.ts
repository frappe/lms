/**
 * Event.vue's reads go out as GET: the server serves them on GET only.
 */
import { describe, expect, it, vi } from 'vitest'
import { shallowMount } from '@vue/test-utils'
import { reactive } from 'vue'

const { resources } = vi.hoisted(() => ({ resources: [] as any[] }))

vi.mock('frappe-ui', () => ({
	createResource: (options: any) => {
		const resource = {
			...options,
			data: null,
			reload: vi.fn(),
			submit: vi.fn(),
			fetch: vi.fn(),
		}
		resources.push(resource)
		return resource
	},
	toast: { success: vi.fn(), error: vi.fn() },
	Button: {},
	Dialog: {},
	FormControl: {},
	Rating: {},
	Tabs: {},
	Tooltip: {},
}))

vi.stubGlobal('__', (text: string) => text)

describe('Event modal', () => {
	it('reads the default template and the outcome with GET', async () => {
		const { default: Event } = await import('@/components/Modals/Event.vue')
		shallowMount(Event, {
			props: { event: { name: 'CR-0001', evaluator: 'evaluator@example.com' } },
			global: {
				provide: {
					$user: reactive({ data: null }),
					$dayjs: () => ({ format: () => '' }),
				},
				mocks: { __: (text: string) => text },
			},
		})
		const methodOf = (name: string) =>
			resources.find((resource) => resource.url.endsWith(`.${name}`))?.method
		expect(methodOf('get_default_template')).toBe('GET')
		expect(methodOf('get_evaluation_outcome')).toBe('GET')
	})
})
