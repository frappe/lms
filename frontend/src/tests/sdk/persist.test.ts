import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const store = vi.hoisted(() => new Map<string, string>())
vi.mock('idb-keyval', () => ({
	get: async (key: string) => store.get(key),
	set: async (key: string, value: string) => void store.set(key, value),
	keys: async () => [...store.keys()],
	delMany: async (keys: string[]) => keys.forEach((key) => store.delete(key)),
}))

const signIn = (user: string) => {
	document.cookie = `user_id=${encodeURIComponent(user)}`
}

describe('persisted responses', () => {
	beforeEach(() => {
		vi.stubGlobal('indexedDB', {})
		vi.resetModules()
		store.clear()
		localStorage.clear()
		store.set('other-app:key', 'kept')
	})
	afterEach(() => vi.unstubAllGlobals())

	it('keys each response by its user and clears them when the user changes', async () => {
		signIn('ana@example.com')
		const persist = await import('@/data/sdk/swr/persist')
		await persist.savePersisted('method?x=1', { message: 1 })
		expect([...store.keys()]).toContain('frappe-vue-sdk:ana@example.com:method?x=1')

		vi.resetModules()
		signIn('ben@example.com')
		const next = await import('@/data/sdk/swr/persist')
		await next.savePersisted('method?x=1', { message: 2 })
		expect([...store.keys()].sort()).toEqual([
			'frappe-vue-sdk:ben@example.com:method?x=1',
			'other-app:key',
		])
	})

	it('clears every stored response on logout', async () => {
		signIn('ana@example.com')
		const persist = await import('@/data/sdk/swr/persist')
		await persist.savePersisted('method', { message: 1 })
		await persist.clearPersisted()
		expect([...store.keys()]).toEqual(['other-app:key'])
	})
})
