import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createQueryCache } from '@/data/sdk/cache/store'

function deferred<T>() {
	let resolve!: (value: T) => void
	const promise = new Promise<T>((r) => (resolve = r))
	return { promise, resolve }
}

describe('query cache', () => {
	it('two fetches for one key while the first is in flight make one request', async () => {
		const cache = createQueryCache()
		const fetcher = vi.fn(async () => 'value')
		const results = await Promise.all([
			cache.fetch(['k'], fetcher),
			cache.fetch(['k'], fetcher),
		])
		expect(fetcher).toHaveBeenCalledOnce()
		expect(results).toEqual(['value', 'value'])
	})

	it('a fetch inside dedupingInterval returns cached data without calling the fetcher', async () => {
		const cache = createQueryCache()
		const fetcher = vi.fn(async () => 'value')
		await cache.fetch(['k'], fetcher, { dedupingInterval: 2000 })
		expect(await cache.fetch(['k'], fetcher, { dedupingInterval: 2000 })).toBe(
			'value',
		)
		expect(fetcher).toHaveBeenCalledOnce()
		await cache.fetch(['k'], fetcher, { force: true, dedupingInterval: 2000 })
		expect(fetcher).toHaveBeenCalledTimes(2)
	})

	it('invalidate marks matching entries stale and calls refetch only for subscribed ones', async () => {
		const cache = createQueryCache()
		await cache.fetch(['course', 'py', 'outline'], async () => 1)
		await cache.fetch(['course', 'py', 'tags'], async () => 2)
		await cache.fetch(['course', 'js'], async () => 3)
		const refetch = vi.fn(async () => undefined)
		cache.subscribe(['course', 'py', 'outline'], () => undefined, refetch)
		await cache.invalidate(['course', 'py'])
		expect(refetch).toHaveBeenCalledOnce()
		expect(cache.get(['course', 'py', 'tags'])?.stale).toBe(true)
		expect(cache.get(['course', 'js'])?.stale).toBe(false)
	})

	it('invalidate during an in-flight fetch fetches again after it', async () => {
		const cache = createQueryCache()
		const first = deferred<string>()
		const fetcher = vi
			.fn()
			.mockReturnValueOnce(first.promise)
			.mockResolvedValueOnce('new')
		const refetch = () => cache.fetch(['k'], fetcher)
		cache.subscribe(['k'], () => undefined, refetch)
		const loading = cache.fetch(['k'], fetcher)
		const invalidated = cache.invalidate(['k'])
		first.resolve('old')
		await loading
		await invalidated
		expect(fetcher).toHaveBeenCalledTimes(2)
		expect(cache.get(['k'])?.data).toBe('new')
	})

	it('a failed fetch keeps the previous data and sets error', async () => {
		const cache = createQueryCache()
		await cache.fetch(['k'], async () => 'value')
		const error = new Error('boom')
		await expect(
			cache.fetch(['k'], () => Promise.reject(error), { force: true }),
		).rejects.toBe(error)
		expect(cache.get(['k'])).toMatchObject({ data: 'value', error })
	})

	it('setData with a function gets the old value and notifies subscribers', async () => {
		const cache = createQueryCache()
		await cache.fetch(['k'], async () => 1)
		const listener = vi.fn()
		cache.subscribe(['k'], listener)
		cache.setData<number>(['k'], (old) => (old ?? 0) + 1)
		expect(cache.get(['k'])?.data).toBe(2)
		expect(listener).toHaveBeenCalled()
	})

	it('clear empties everything', async () => {
		const cache = createQueryCache()
		await cache.fetch(['a'], async () => 1)
		await cache.fetch(['b'], async () => 2)
		cache.clear()
		expect(cache.find([])).toEqual([])
	})

	it('a forced fetch while one is in flight fetches again after it, so it sees a write made in between', async () => {
		const cache = createQueryCache()
		const first = deferred<string>()
		const fetcher = vi
			.fn()
			.mockReturnValueOnce(first.promise)
			.mockResolvedValueOnce('after write')
		const loading = cache.fetch(['k'], fetcher)
		const forced = cache.fetch(['k'], fetcher, { force: true })
		first.resolve('before write')
		await loading
		expect(await forced).toBe('after write')
		expect(fetcher).toHaveBeenCalledTimes(2)
	})

	describe('eviction', () => {
		beforeEach(() => vi.useFakeTimers())
		afterEach(() => vi.useRealTimers())

		it('drops an entry nobody subscribes to, once it has been idle past the delay', async () => {
			const cache = createQueryCache()
			await cache.fetch(['unwatched'], async () => 1)
			const stop = cache.subscribe(['watched'], () => undefined)
			cache.setData(['watched'], 2)
			vi.advanceTimersByTime(10 * 60_000)
			cache.setData(['next'], 3)
			expect(cache.get(['unwatched'])).toBeUndefined()
			expect(cache.get(['watched'])?.data).toBe(2)
			stop()
			vi.advanceTimersByTime(10 * 60_000)
			cache.setData(['later'], 4)
			expect(cache.get(['watched'])).toBeUndefined()
		})

		it('keeps an entry that was used again before the delay, and leaves no timer behind', () => {
			const cache = createQueryCache()
			cache.setData(['k'], 1)
			vi.advanceTimersByTime(4 * 60_000)
			cache.subscribe(['k'], () => undefined)()
			vi.advanceTimersByTime(4 * 60_000)
			cache.setData(['next'], 2)
			expect(cache.get(['k'])?.data).toBe(1)
			expect(vi.getTimerCount()).toBe(0)
		})
	})
})
