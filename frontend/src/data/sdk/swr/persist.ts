import { watch, type Ref } from 'vue'
import { readPersisted } from '../cache/persist'
import { readCache, writeCache, type SWRCache } from './cache'

export { clearPersisted, savePersisted } from '../cache/persist'

/** Shows the stored data for each key until the fetch for it answers. */
export function usePersistedData(
	cache: SWRCache,
	key: Ref<string | null>,
	ttl?: number,
) {
	if (typeof indexedDB === 'undefined') return
	watch(
		key,
		async (k) => {
			if (!k || readCache(cache, k) !== undefined) return
			const stored = await readPersisted(k)
			if (stored === undefined || readCache(cache, k) !== undefined) return
			await writeCache(cache, k, stored, ttl)
		},
		{ immediate: true },
	)
}
