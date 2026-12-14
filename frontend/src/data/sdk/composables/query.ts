import { toValue, type MaybeRefOrGetter } from 'vue'
import { useFrappe } from '../context'
import { clearPersisted } from '../cache/persist'
import { normalizeKey, type QueryKey } from '../cache/keys'
import type { Updater } from '../cache/store'
import type { SWRResponse } from '../types'
import { callQuery, useFrappeGetCall, type CallOptions } from './call'

export interface FrappeQueryOptions<T = any> extends CallOptions<T> {
	key: MaybeRefOrGetter<QueryKey>
	method: string
}

/** Bundles a query's options once, typed, for `useFrappeQuery` and `prefetch`. */
export const frappeQuery = <T = any>(options: FrappeQueryOptions<T>) => options

export function useFrappeQuery<T = any>(
	query: FrappeQueryOptions<T>,
): SWRResponse<T> {
	return useFrappeGetCall<T>(query)
}

/** Loads a query into the cache ahead of the page that shows it. */
export function prefetch<T = any>(query: FrappeQueryOptions<T>) {
	const { call, preload } = useFrappe()
	const { key, fetch } = callQuery<T>(call, query)
	const resolved = normalizeKey(key())?.map((part) => toValue(part))
	return resolved ? preload(resolved, fetch) : Promise.resolve()
}

/** The app's cache controls, mirroring SWR's `useSWRConfig()`. */
export function useSWRConfig() {
	const { mutate, preload, cache, swrConfig } = useFrappe()
	return { mutate, preload, cache, config: swrConfig }
}

/** The app's cache by key prefix: `invalidate(['course', name])` refreshes all of a course. */
export function useFrappeCache() {
	const { cache } = useFrappe()
	return {
		invalidate: (prefix: QueryKey, options?: { exact?: boolean }) =>
			cache.invalidate(prefix, options),
		setData: <T>(key: QueryKey, data: Updater<T>) => cache.setData(key, data),
		getData: <T>(key: QueryKey) => cache.get<T>(key)?.data,
		/** The cached keys under `prefix`. */
		getKeys: (prefix: QueryKey) => cache.find(prefix).map((entry) => entry.key),
		remove: (prefix: QueryKey, options?: { exact?: boolean }) =>
			cache.remove(prefix, options),
		/** Also drops the stored copies, e.g. on logout. */
		clear: async () => {
			cache.clear()
			await clearPersisted()
		},
	}
}
