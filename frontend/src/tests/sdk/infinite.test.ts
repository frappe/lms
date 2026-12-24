import { describe, expect, it } from 'vitest'
import { ref } from 'vue'
import { useFrappeInfiniteCall } from '@/data/sdk'
import { flush, setup, waitFor } from './helpers'
import type { MockRequest } from './helpers'

const startOf = (req: MockRequest) =>
	Number(req.params?.get?.('start') ?? JSON.parse(req.data).start)

// Every page is full, as when the server caps it below what was asked.
const fullPages = (req: MockRequest) => ({
	data: { message: [startOf(req), startOf(req) + 1].map((n) => ({ n })) },
})

const numbers = (rows: { n: number }[]) => rows.map((row) => row.n)

describe('useFrappeInfiniteCall', () => {
	it('loadMore appends the next page by start', async () => {
		const { result, requests } = setup(
			() =>
				useFrappeInfiniteCall<{ n: number }>({
					method: 'lms.get_courses',
					params: { published: 1 },
					pageLength: 2,
				}),
			fullPages,
		)
		await waitFor(() => result.rows.value.length === 2)
		await result.loadMore()
		await result.loadMore()
		expect(numbers(result.rows.value)).toEqual([0, 1, 2, 3, 4, 5])
		expect(result.hasMore.value).toBe(true)
		expect(requests.map((req) => [req.method, startOf(req)])).toEqual([
			['GET', 0],
			['GET', 2],
			['GET', 4],
		])
	})

	it('sends a dict param in a POST body', async () => {
		const { result, requests } = setup(
			() =>
				useFrappeInfiniteCall({
					method: 'lms.get_batches',
					params: { filters: { published: 1 } },
					pageLength: 2,
				}),
			fullPages,
		)
		await waitFor(() => result.rows.value.length === 2)
		await result.loadMore()
		expect(requests.map((req) => req.method)).toEqual(['POST', 'POST'])
	})

	it('hasMore is false after a short page', async () => {
		const { result } = setup(
			() => useFrappeInfiniteCall({ method: 'm', params: {}, pageLength: 5 }),
			() => ({ data: { message: [{ n: 0 }] } }),
		)
		await waitFor(() => result.rows.value.length === 1)
		expect(result.hasMore.value).toBe(false)
	})

	it('a params change resets to page one and drops a late page from the old params', async () => {
		const filter = ref('a')
		let release!: () => void
		const { result, requests } = setup(
			() =>
				useFrappeInfiniteCall<{ n: number }>({
					method: 'm',
					params: () => ({ filter: filter.value }),
					pageLength: 2,
				}),
			async (req) => {
				if (startOf(req) > 0) await new Promise<void>((r) => (release = r))
				return fullPages(req)
			},
		)
		await waitFor(() => result.rows.value.length === 2)
		const late = result.loadMore()
		await flush()
		filter.value = 'b'
		await waitFor(() => requests.length === 3)
		await flush()
		release()
		await late
		expect(numbers(result.rows.value)).toEqual([0, 1])
	})

	it('invalidate reloads from page one', async () => {
		const { result, frappe, requests } = setup(
			() =>
				useFrappeInfiniteCall<{ n: number }>({
					method: 'm',
					params: { course: 'py' },
					pageLength: 2,
				}),
			fullPages,
		)
		await waitFor(() => result.rows.value.length === 2)
		await result.loadMore()
		expect(result.rows.value).toHaveLength(4)
		await frappe.cache.invalidate(['m', { course: 'py' }])
		expect(numbers(result.rows.value)).toEqual([0, 1])
		expect(requests).toHaveLength(3)
	})

	it('a page that lands after a refresh is dropped instead of leaving a gap', async () => {
		let version = 0
		let release: () => void = () => {}
		const { result } = setup(
			() =>
				useFrappeInfiniteCall<{ n: number }>({
					method: 'm',
					params: {},
					pageLength: 2,
				}),
			async (req) => {
				const start = startOf(req)
				if (start === 2)
					await new Promise<void>((resolve) => (release = resolve))
				return {
					data: {
						message: [start, start + 1].map((n) => ({ n: n + version })),
					},
				}
			},
		)
		await waitFor(() => result.rows.value.length === 2)
		const more = result.loadMore()
		await flush()
		version = 100
		await result.refresh()
		release()
		await more
		expect(numbers(result.rows.value)).toEqual([100, 101])
	})
})
