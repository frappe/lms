import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, withDirectives } from 'vue'
import { mount } from '@vue/test-utils'
import { FrappeVue, frappeQuery } from '@/data'
import type { FrappeConfig } from '@/data'
import { PREFETCH_DELAY_MS, vPrefetch } from '@/directives/prefetch'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'

const query = frappeQuery({
	method: 'lms.test.read',
	params: { name: 'C-1' },
	key: ['lms.test.read', { name: 'C-1' }],
})

let requests: MockRequest[]
let frappe: FrappeConfig

beforeEach(() => {
	vi.useFakeTimers()
	;({ requests, frappe } = installFrappe(() => message('ok')))
})
afterEach(() => vi.useRealTimers())

const Card = defineComponent({
	setup: () => () => withDirectives(h('article'), [[vPrefetch, query]]),
})
const mountCard = () =>
	mount(Card, { global: { plugins: [[FrappeVue, frappe]] } })
const reads = () => requests.filter((req) => methodOf(req) === 'lms.test.read')

describe('v-prefetch', () => {
	it('loads once the pointer rests on the element', async () => {
		const card = mountCard()
		await card.trigger('pointerenter')
		vi.advanceTimersByTime(PREFETCH_DELAY_MS - 1)
		expect(reads()).toHaveLength(0)
		vi.advanceTimersByTime(1)
		await vi.runAllTimersAsync()
		expect(reads()).toHaveLength(1)
	})

	it('loads on keyboard focus too', async () => {
		const card = mountCard()
		await card.trigger('focusin')
		await vi.runAllTimersAsync()
		expect(reads()).toHaveLength(1)
	})

	it('loads nothing when the pointer leaves before the delay', async () => {
		const card = mountCard()
		await card.trigger('pointerenter')
		vi.advanceTimersByTime(PREFETCH_DELAY_MS / 2)
		await card.trigger('pointerleave')
		await vi.runAllTimersAsync()
		expect(reads()).toHaveLength(0)
	})

	it('cancels a pending load when the element goes away', async () => {
		const card = mountCard()
		await card.trigger('pointerenter')
		card.unmount()
		await vi.runAllTimersAsync()
		expect(reads()).toHaveLength(0)
	})

	it('skips a query the cache already holds', async () => {
		frappe.cache.setData(['lms.test.read', { name: 'C-1' }], {
			message: 'held',
		})
		const card = mountCard()
		await card.trigger('pointerenter')
		await vi.runAllTimersAsync()
		expect(reads()).toHaveLength(0)
	})

	// Last: the scroll it fires is remembered for the module.
	it('loads nothing while the page scrolls under the pointer', async () => {
		const card = mountCard()
		window.dispatchEvent(new Event('scroll'))
		await card.trigger('pointerenter')
		await vi.runAllTimersAsync()
		expect(reads()).toHaveLength(0)
	})
})
