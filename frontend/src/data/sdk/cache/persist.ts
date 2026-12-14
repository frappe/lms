import { watch, type Ref } from 'vue'
import { readUserCookie } from '../composables/utils'
import { hashKey, type QueryKey } from './keys'
import type { QueryCache } from './store'

const PREFIX = 'frappe-vue-sdk:'
// Who the stored data belongs to, so the next user on the browser starts clean.
const OWNER_KEY = `${PREFIX}owner`

const currentUser = () => readUserCookie() ?? 'Guest'
const storageKey = (key: string) => `${PREFIX}${currentUser()}:${key}`
const hasIndexedDB = () => typeof indexedDB !== 'undefined'

// The database idb-keyval used, so entries stored before it was dropped are still cleared.
let database: Promise<IDBDatabase> | null = null
const openDatabase = () =>
	(database ??= new Promise((resolve, reject) => {
		const request = indexedDB.open('keyval-store')
		request.onupgradeneeded = () => request.result.createObjectStore('keyval')
		request.onsuccess = () => resolve(request.result)
		request.onerror = () => reject(request.error)
	}))

async function inStore<T>(
	mode: IDBTransactionMode,
	run: (store: IDBObjectStore) => IDBRequest<T> | undefined,
): Promise<T | undefined> {
	const store = (await openDatabase())
		.transaction('keyval', mode)
		.objectStore('keyval')
	const request = run(store)
	if (!request) return undefined
	return new Promise((resolve, reject) => {
		request.onsuccess = () => resolve(request.result)
		request.onerror = () => reject(request.error)
	})
}

/** Drops every response the SDK stored, for every user. */
export async function clearPersisted() {
	localStorage.removeItem(OWNER_KEY)
	if (!hasIndexedDB()) return
	const stored =
		(await inStore('readonly', (s) => s.getAllKeys()).catch(() => [])) ?? []
	const ours = stored.filter((key) => String(key).startsWith(PREFIX))
	await inStore('readwrite', (s) =>
		ours.map((key) => s.delete(key)).pop(),
	).catch(() => undefined)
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
	await inStore('readwrite', (s) =>
		s.put(JSON.stringify(value), storageKey(key)),
	).catch(() => undefined)
}

export async function readPersisted<T>(key: string): Promise<T | undefined> {
	if (!hasIndexedDB()) return undefined
	await forgetOtherUsers()
	const stored = await inStore<string>('readonly', (s) =>
		s.get(storageKey(key)),
	).catch(() => undefined)
	return stored === undefined ? undefined : JSON.parse(stored)
}

/** Shows the stored data for each key until the fetch for it answers. */
export function usePersistedData(cache: QueryCache, key: Ref<QueryKey | null>) {
	if (!hasIndexedDB()) return
	watch(
		key,
		async (k) => {
			if (!k || cache.get(k)?.data !== undefined) return
			const stored = await readPersisted(hashKey(k))
			if (stored !== undefined) cache.setData(k, stored, { seed: true })
		},
		{ immediate: true },
	)
}
