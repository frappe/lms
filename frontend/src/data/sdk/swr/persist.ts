import { watch, type Ref } from 'vue'
import { delMany, get, keys, set } from 'idb-keyval'
import { readUserCookie } from '../composables/utils'
import { readCache, writeCache, type SWRCache } from './cache'

const PREFIX = 'frappe-vue-sdk:'
// Who the stored data belongs to, so the next user on the browser starts clean.
const OWNER_KEY = `${PREFIX}owner`

const currentUser = () => readUserCookie() ?? 'Guest'
const storageKey = (key: string) => `${PREFIX}${currentUser()}:${key}`

const hasIndexedDB = () => typeof indexedDB !== 'undefined'

/** Drops every response the SDK stored, for every user. */
export async function clearPersisted() {
	localStorage.removeItem(OWNER_KEY)
	if (!hasIndexedDB()) return
	const stored = await keys().catch(() => [])
	const ours = stored.filter(
		(key) => typeof key === 'string' && key.startsWith(PREFIX),
	)
	await delMany(ours).catch(() => undefined)
}

let ownerChecked: Promise<void> | null = null
let checkedFor: string | null = null

/** Clears what another user stored, once per user seen. */
function forgetOtherUsers(): Promise<void> {
	const user = currentUser()
	if (ownerChecked && checkedFor === user) return ownerChecked
	checkedFor = user
	ownerChecked = (async () => {
		if (localStorage.getItem(OWNER_KEY) === user) return
		await clearPersisted()
		localStorage.setItem(OWNER_KEY, user)
	})()
	return ownerChecked
}

export async function savePersisted(key: string, value: unknown) {
	if (!hasIndexedDB()) return
	await forgetOtherUsers()
	await set(storageKey(key), JSON.stringify(value)).catch(() => undefined)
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
			await forgetOtherUsers()
			const stored = await get<string>(storageKey(k)).catch(() => undefined)
			if (stored === undefined || readCache(cache, k) !== undefined) return
			await writeCache(cache, k, JSON.parse(stored), ttl)
		},
		{ immediate: true },
	)
}
