import { afterEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { useFrappeAuth, useFrappeGetCall, useSWR } from '@/data/sdk'
import { flush, setup, waitFor } from './helpers'

describe('useSWR', () => {
	afterEach(() => vi.useRealTimers())

	it('a getter key that changes while the old request is in flight never shows the old response under the new key', async () => {
		const id = ref('a')
		const gates: Record<string, (value: string) => void> = {}
		const { result } = setup(() =>
			useSWR(
				() => ['item', id.value],
				([, which]) =>
					new Promise<string>((resolve) => (gates[which as string] = resolve)),
			),
		)
		await flush()
		id.value = 'b'
		await flush()
		gates.a!('old')
		await flush()
		expect(result.data.value).toBeUndefined()
		gates.b!('new')
		await waitFor(() => result.data.value === 'new')
	})

	it('refetches on window focus when revalidateOnFocus', async () => {
		const fetcher = vi.fn(async () => 'value')
		const { result } = setup(() =>
			useSWR(['k'], fetcher, { revalidateOnFocus: true, dedupingInterval: 0 }),
		)
		await waitFor(() => result.data.value === 'value')
		window.dispatchEvent(new Event('focus'))
		await waitFor(() => fetcher.mock.calls.length === 2)
	})

	it('retries a failed read errorRetryCount times', async () => {
		vi.useFakeTimers()
		const fetcher = vi.fn(() => Promise.reject(new Error('down')))
		const { result } = setup(() =>
			useSWR(['k'], fetcher, { errorRetryCount: 2, errorRetryInterval: 10 }),
		)
		await vi.advanceTimersByTimeAsync(1000)
		expect(fetcher).toHaveBeenCalledTimes(3)
		expect(result.error.value).toBeInstanceOf(Error)
	})

	it('enabled false skips the fetch', async () => {
		const enabled = ref(false)
		const { result, requests } = setup(
			() => useFrappeGetCall('ping', undefined, undefined, { enabled }),
			() => ({ data: { message: 'pong' } }),
		)
		await flush()
		expect(requests).toHaveLength(0)
		expect(result.isLoading.value).toBe(false)
		enabled.value = true
		await waitFor(() => result.data.value !== undefined)
	})

	it('refresh fetches again past the deduping interval', async () => {
		const { result, requests } = setup(
			() => useFrappeGetCall('ping'),
			() => ({ data: { message: 'pong' } }),
		)
		await waitFor(() => result.data.value !== undefined)
		await result.refresh()
		expect(requests).toHaveLength(2)
		expect(result.isFetching.value).toBe(false)
	})

	it('logout clears the in-memory cache', async () => {
		document.cookie = 'user_id=a%40b.c'
		const { result, frappe } = setup(
			() => ({ auth: useFrappeAuth(), read: useFrappeGetCall('lms.private') }),
			(req) =>
				req.url.endsWith('/logout')
					? { data: {} }
					: { data: { message: 'a@b.c' } },
		)
		await waitFor(() => result.read.data.value !== undefined)
		await result.auth.logout()
		document.cookie = 'user_id=; expires=Thu, 01 Jan 1970 00:00:00 GMT'
		expect(frappe.cache.find([])).toEqual([])
		expect(result.read.data.value).toBeUndefined()
	})

	it('a clear shows nothing from before, even with keepPreviousData', async () => {
		let calls = 0
		const { result, frappe } = setup(() =>
			useSWR(['k'], async () => `v${++calls}`, { keepPreviousData: true }),
		)
		await waitFor(() => result.data.value === 'v1')
		frappe.cache.clear()
		expect(result.data.value).toBeUndefined()
		await result.refresh()
		expect(result.data.value).toBe('v2')
	})

	it('a refetch deferred past a key change never sends the new params under the old key', async () => {
		const id = ref('a')
		const gates: (() => void)[] = []
		const sent: string[] = []
		const { result, frappe } = setup(() =>
			useSWR(
				() => ['item', id.value],
				() => {
					const which = id.value
					sent.push(which)
					return new Promise<string>((resolve) =>
						gates.push(() => resolve(`${which}-data`)),
					)
				},
			),
		)
		await flush()
		void frappe.cache.invalidate(['item'])
		id.value = 'b'
		await flush()
		gates.forEach((open) => open())
		await waitFor(() => result.data.value === 'b-data')
		await flush()
		expect(sent).toEqual(['a', 'b'])
		const old = frappe.cache.get(['item', 'a'])
		expect(old?.data).toBeUndefined()
		expect(old?.error).toBeUndefined()
	})
})
