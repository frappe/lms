import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'
import { FrappeVue } from '@/data'

vi.mock('@framework/ui/telemetry/index', () => ({
	useTelemetry: () => ({ capture: vi.fn() }),
}))
vi.mock('@/stores/session', () => ({ sessionStore: () => ({ brand: {} }) }))
vi.mock('vue-router', () => ({
	useRoute: () => ({ query: {} }),
	useRouter: () => ({ push: vi.fn() }),
}))

// Not a static import: without vue-tsc, tsc cannot resolve a .vue module.
const { default: Billing } = await import('@/pages/Billing.vue' as string)

const METHODS = 'lms.lms.doctype.lms_payment.lms_payment.'

const paramsOf = (req: MockRequest) => {
	const params: Record<string, string> = {}
	req.params?.forEach((value: string, key: string) => (params[key] = value))
	return params
}

function mountBilling() {
	const { requests, frappe } = installFrappe((req) => {
		const method = methodOf(req).replace(METHODS, '')
		if (method === 'get_billing_details')
			return message({ access: true, address: { country: 'India' } })
		if (method === 'get_order_summary')
			return message({ title: 'Python', total_amount: 100 })
	})
	const wrapper = mount(Billing, {
		props: { type: 'course', name: 'python' },
		global: {
			plugins: [[FrappeVue, frappe]],
			provide: { $user: { data: { name: 'ada@example.com' } } },
			mocks: { __: (text: string) => text },
			stubs: { PageHeader: true, Link: true },
		},
	})
	return { wrapper, requests }
}

describe('the billing page', () => {
	it('asks for access, then the order summary in the billing country', async () => {
		const { wrapper, requests } = mountBilling()
		await flushPromises()

		expect(
			requests.map((req) => [req.method, methodOf(req).replace(METHODS, '')])
		).toEqual([
			['GET', 'get_billing_details'],
			['GET', 'get_order_summary'],
		])
		expect(paramsOf(requests[0])).toEqual({ kind: 'course', name: 'python' })
		expect(paramsOf(requests[1])).toEqual({
			kind: 'course',
			name: 'python',
			country: 'India',
		})
		expect(wrapper.text()).toContain('Python')
		wrapper.unmount()
	})
})
