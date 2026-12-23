import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const store = new Map<string, string>()

// Just enough of IndexedDB for one object store.
function request<T>(result: () => T) {
	const req: any = {}
	queueMicrotask(() => {
		req.result = result()
		req.onsuccess?.()
	})
	return req
}
const objectStore = {
	get: (key: string) => request(() => store.get(key)),
	put: (value: string, key: string) =>
		request(() => void store.set(key, value)),
	getAllKeys: () => request(() => [...store.keys()]),
	delete: (key: string) => request(() => void store.delete(key)),
}
const fakeIndexedDB = {
	open: () => {
		const req = request(() => ({
			transaction: () => ({ objectStore: () => objectStore }),
		}))
		return req
	},
}

const signIn = (user: string) => {
	document.cookie = `user_id=${encodeURIComponent(user)}`
}

describe('persisted responses', () => {
	beforeEach(() => {
		vi.stubGlobal('indexedDB', fakeIndexedDB)
		vi.resetModules()
		store.clear()
		localStorage.clear()
		store.set('other-app:key', 'kept')
	})
	afterEach(() => vi.unstubAllGlobals())

	it('keys each response by its user and clears them when the user changes', async () => {
		signIn('ana@example.com')
		const persist = await import('@/data/sdk/cache/persist')
		await persist.savePersisted('method?x=1', { message: 1 })
		expect([...store.keys()]).toContain(
			'frappe-vue-sdk:ana@example.com:method?x=1',
		)

		vi.resetModules()
		signIn('ben@example.com')
		const next = await import('@/data/sdk/cache/persist')
		await next.savePersisted('method?x=1', { message: 2 })
		expect([...store.keys()].sort()).toEqual([
			'frappe-vue-sdk:ben@example.com:method?x=1',
			'other-app:key',
		])
	})

	it("does not read another user's stored entries", async () => {
		signIn('ana@example.com')
		const persist = await import('@/data/sdk/cache/persist')
		await persist.savePersisted('method', { message: 'ana' })
		expect(await persist.readPersisted('method')).toEqual({ message: 'ana' })
		signIn('ben@example.com')
		expect(await persist.readPersisted('method')).toBeUndefined()
		expect([...store.keys()]).toEqual(['other-app:key'])
	})

	it('clears every stored response of every user on logout', async () => {
		signIn('ana@example.com')
		const persist = await import('@/data/sdk/cache/persist')
		await persist.savePersisted('method', { message: 1 })
		store.set('frappe-vue-sdk:ben@example.com:method', '{}')
		await persist.clearPersisted()
		expect([...store.keys()]).toEqual(['other-app:key'])
	})
})
