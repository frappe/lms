import { useFrappe } from '../context'
import { hashKey, normalizeKey, type QueryKey } from './keys'
import type { QueryCache } from './store'
import type { GlobalMutator, SWRConfiguration } from '../types'

/** The app's cache controls, mirroring SWR's `useSWRConfig()`. */
export function useSWRConfig() {
	const { mutate, preload, cache, swrConfig } = useFrappe()
	return { mutate, preload, cache, config: swrConfig }
}

/** SWR's `mutate`: a string or array key matches exactly; a function gets each key. */
export function createGlobalMutate(cache: QueryCache): GlobalMutator {
	return async (matcher, data, opts = {}) => {
		const keys =
			typeof matcher === 'function'
				? cache
						.find([])
						.map((entry) => entry.key)
						.filter(matcher)
				: [normalizeKey(matcher)]
						.filter((key): key is QueryKey => !!key)
						.map(snapshot)
		const results = await Promise.all(
			keys.map(async (key) => {
				if (data !== undefined) {
					const current = cache.get(key)?.data
					const value = await (typeof data === 'function'
						? (data as (current: unknown) => unknown)(current)
						: data)
					cache.setData(key, value)
				}
				if (opts.revalidate !== false) {
					await cache.invalidate(key, { exact: true })
				}
				return cache.get<any>(key)?.data
			}),
		)
		return results[0]
	}
}

// A key may hold reactive objects; the cache keeps a plain copy.
const snapshot = (key: QueryKey): QueryKey => JSON.parse(hashKey(key))

export function createPreload(cache: QueryCache, config: SWRConfiguration) {
	return <Data>(key: QueryKey, fetcher: () => Promise<Data>) =>
		cache
			.fetch(snapshot(key), fetcher, {
				dedupingInterval: config.dedupingInterval ?? 2000,
			})
			.then(
				() => undefined,
				() => undefined,
			)
}
