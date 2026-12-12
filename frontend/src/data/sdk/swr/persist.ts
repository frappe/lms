import { watch, type Ref } from 'vue'
import { get, set } from 'idb-keyval'
import { readCache, writeCache, type SWRCache } from './cache'

const storageKey = (key: string) => `frappe-vue-sdk:${key}`

const hasIndexedDB = () => typeof indexedDB !== 'undefined'

export function savePersisted(key: string, value: unknown) {
	if (!hasIndexedDB()) return Promise.resolve()
	return set(storageKey(key), JSON.stringify(value)).catch(() => undefined)
}

/** Shows the stored data for each key until the fetch for it answers. */
export function usePersistedData(
	cache: SWRCache,
	key: Ref<string | null>,
	ttl?: number,
) {
	if (!hasIndexedDB()) return
	watch(
		key,
		async (k) => {
			if (!k || readCache(cache, k) !== undefined) return
			const stored = await get<string>(storageKey(k)).catch(() => undefined)
			if (stored === undefined || readCache(cache, k) !== undefined) return
			await writeCache(cache, k, JSON.parse(stored), ttl)
		},
		{ immediate: true },
	)
}
