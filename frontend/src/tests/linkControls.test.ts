import { beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { Respond } from './helpers/frappe'
import { FrappeVue } from '@/data'
import type { FrappeConfig } from '@/data'
import type { MockRequest } from './helpers/frappe'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import Link from '@/components/Controls/Link.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import MultiLink from '@/components/Controls/MultiLink.vue'

vi.mock('@/stores/settings', () => ({
	useSettings: () => reactive({ isSettingsOpen: false }),
}))

const ROWS = [
	{ value: 'c1', label: 'c1', description: 'Python' },
	{ value: 'c2', label: 'c2', description: 'Rust' },
]

let plugins: [typeof FrappeVue, FrappeConfig][]
/** The SDK, with this mount's swrv reading the same cache. */
const serve = (respond: Respond) => {
	const installed = installFrappe(respond)
	plugins = [[FrappeVue, installed.frappe]]
	return installed
}

let requests: MockRequest[]
const body = (req: MockRequest) => JSON.parse(req.data)

beforeEach(() => {
	;({ requests } = serve(() => message(ROWS)))
})

describe('Link', () => {
	const mountLink = (modelValue = '') =>
		mount(Link, {
			props: { doctype: 'LMS Course', modelValue, titleFirst: true },
			global: {
				plugins,
				stubs: { Combobox: true },
			},
		})
	const shown = (wrapper: ReturnType<typeof mountLink>) =>
		wrapper.findComponent({ name: 'Combobox' }).props('options')

	it('resolves a preselected docname to its title through a POST', async () => {
		const wrapper = mountLink('c2')
		await flushPromises()
		expect(requests.map((req) => req.method)).toEqual(['POST'])
		expect(methodOf(requests[0])).toBe('frappe.desk.search.search_link')
		expect(body(requests[0])).toMatchObject({
			txt: 'c2',
			doctype: 'LMS Course',
		})
		expect(shown(wrapper)).toEqual([{ label: 'Rust', value: 'c2' }])
	})

	it('searches on reload, and searches again for the same text', async () => {
		const wrapper = mountLink()
		await flushPromises()
		expect(requests).toHaveLength(0)
		;(wrapper.vm as unknown as { reload: () => void }).reload()
		await flushPromises()
		;(wrapper.vm as unknown as { reload: () => void }).reload()
		await flushPromises()
		expect(requests.map((req) => body(req).txt)).toEqual(['', ''])
		expect(shown(wrapper)).toEqual([
			{ label: 'Python', value: 'c1', description: 'c1' },
			{ label: 'Rust', value: 'c2', description: 'c2' },
		])
	})
})

describe('MultiLink', () => {
	const mountMultiLink = (modelValue: string[]) =>
		mount(MultiLink, {
			props: { doctype: 'LMS Course', modelValue },
			global: {
				plugins,
				stubs: { MultiSelect: true },
			},
		})

	it('labels saved values by name before the picker opens', async () => {
		const wrapper = mountMultiLink(['c1'])
		await flushPromises()
		expect(requests).toHaveLength(1)
		expect(requests[0].method).toBe('POST')
		expect(body(requests[0])).toMatchObject({
			filters: JSON.stringify({ name: ['in', ['c1']] }),
			names: JSON.stringify(['c1']),
			page_length: 1,
		})
		const options = wrapper
			.findComponent({ name: 'MultiSelect' })
			.props('options')
		expect(options).toEqual([
			{ label: 'c1', value: 'c1', description: 'Python' },
		])
	})

	it('searches through a POST on reload', async () => {
		const wrapper = mountMultiLink([])
		;(wrapper.vm as unknown as { reload: (txt: string) => void }).reload('py')
		await flushPromises()
		expect(requests).toHaveLength(1)
		expect(body(requests[0])).toMatchObject({
			txt: 'py',
			doctype: 'LMS Course',
		})
		expect(
			wrapper.findComponent({ name: 'MultiSelect' }).props('options')
		).toHaveLength(2)
	})
})
