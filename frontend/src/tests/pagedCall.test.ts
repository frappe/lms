import { describe, expect, it } from 'vitest'
import { effectScope, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { usePagedCall } from '@/composables/usePagedCall'
import { installFrappe, message } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'

const startOf = (req: MockRequest) => Number(req.params.get('start'))

describe('usePagedCall', () => {
	it('pages by start past a server page cap, and starts over on new params', async () => {
		// Every page is full, as when the server caps it below what was asked.
		const { requests } = installFrappe((req) =>
			message([startOf(req), startOf(req) + 1].map((n) => ({ n })))
		)
		const filters = ref<Record<string, unknown>>({ published: 1 })
		const list = effectScope().run(() =>
			usePagedCall<{ n: number }>(
				'lms.lms.catalog.courses.get_courses',
				() => ({ filters: filters.value }),
				ref(2)
			)
		)!
		await flushPromises()
		await list.next()
		await list.next()
		expect(list.rows.value.map((row) => row.n)).toEqual([0, 1, 2, 3, 4, 5])
		expect(list.hasNextPage.value).toBe(true)
		expect(requests.map((req) => [req.method, startOf(req)])).toEqual([
			['GET', 0],
			['GET', 2],
			['GET', 4],
		])

		filters.value = { published: 0 }
		await flushPromises()
		expect(list.rows.value.map((row) => row.n)).toEqual([0, 1])
	})
	it('sends a dict param in a POST body when asked, for dict-typed endpoints', async () => {
		const { requests } = installFrappe(() => message([{ n: 0 }]))
		const list = effectScope().run(() =>
			usePagedCall<{ n: number }>(
				'lms.lms.catalog.batches.get_batches',
				() => ({ filters: { published: 1 } }),
				ref(1),
				undefined,
				'POST'
			)
		)!
		await flushPromises()
		await list.next()
		expect(requests.map((req) => req.method)).toEqual(['POST', 'POST'])
		const bodies = requests.map((req) => JSON.parse(req.data))
		expect(bodies.map((body) => [body.filters, body.start])).toEqual([
			[{ published: 1 }, 0],
			[{ published: 1 }, 1],
		])
	})
})
