import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'

const { fetches, cache, deferred, methodCalls, methodDeferred } = vi.hoisted(
	() => ({
		fetches: [] as any[],
		cache: new Map<string, any>(),
		deferred: [] as Array<() => void>,
		methodCalls: [] as any[],
		methodDeferred: [] as Array<(rows: any[] | null) => void>,
	})
)

vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<typeof import('frappe-ui')>()),
	// useSettingsMethodResource's resource: one call per reload(), with no
	// caching and no built-in sequencing of its own. The token guard that
	// gives it sequencing lives in the composable, not here.
	createResource: (options: any) => ({
		reload: () => {
			methodCalls.push(options.makeParams())
			return new Promise((resolve) => methodDeferred.push(resolve))
		},
	}),
	createListResource: (options: any) => {
		const key = Array.isArray(options.cache)
			? options.cache.join(':')
			: options.cache
		if (key && cache.has(key)) return cache.get(key)

		const record = () =>
			fetches.push({
				start: out.start,
				pageLength: out.pageLength,
				orFilters: out.orFilters,
				filters: out.filters,
			})

		// Responses resolve only when the test drains them, and each writes the
		// query it was issued for into `data`, so a test can hold two requests
		// open, land them in either order, and see which one won.
		const settle = () => {
			const issuedFor = {
				start: out.start,
				orFilters: out.orFilters,
			}
			return new Promise<any>((resolve) => {
				deferred.push(() => {
					out.data = [{ servedFor: issuedFor }]
					resolve(out.data)
				})
			})
		}

		const out: any = {
			data: [],
			start: 0,
			pageLength: options.pageLength || 20,
			orFilters: options.orFilters,
			filters: options.filters,
			hasNextPage: true,
			list: {
				loading: false,
				fetch() {
					record()
					return settle()
				},
			},
			update(next: any) {
				Object.assign(out, next)
			},
			reload() {
				const start = out.start
				const pageLength = out.pageLength
				if (out.start > 0) {
					out.start = 0
					out.pageLength = out.data.length
				}
				record()
				out.start = start
				out.pageLength = pageLength
				return settle()
			},
			delete: {
				submit(name: string, callbacks: any) {
					out.deleted = name
					// frappe-ui's delete resource refetches from its OWN onSuccess
					// (listResource.js:161), before any per-call onSuccess runs. The
					// stub left this out, so the overlapping request went unnoticed.
					out.list.fetch()
					callbacks?.onSuccess?.()
				},
			},
		}
		if (key) cache.set(key, out)
		return out
	},
}))

import { useList } from '@/data'
import { usePagedRows } from '@/composables/usePagedRows'
import {
	useSettingsListResource,
	useSettingsMethodResource,
} from '@/composables/useSettingsListResource'

/** Advances microtasks so a queued request is issued, without landing it. */
const issue = async (times = 6) => {
	for (let i = 0; i < times; i++) await Promise.resolve()
}

/** Resolves every queued response so the serialised chain can drain. */
const drain = async () => {
	for (let i = 0; i < 8; i++) {
		deferred.splice(0).forEach((resolve) => resolve())
		await nextTick()
		await Promise.resolve()
	}
}

const build = (overrides: Record<string, any> = {}) =>
	useSettingsListResource({
		doctype: 'LMS Coupon',
		fields: ['name', 'code'],
		searchFields: ['code', 'description'],
		...overrides,
	})

beforeEach(() => {
	fetches.length = 0
	deferred.length = 0
	cache.clear()
	methodCalls.length = 0
	methodDeferred.length = 0
})

/** Lands the oldest outstanding method-resource call with `rows`. */
const landMethod = async (rows: any[] | null) => {
	methodDeferred.shift()?.(rows)
	await Promise.resolve()
	await Promise.resolve()
}

describe('useSettingsListResource', () => {
	it('sends a search to the server as an OR over every search field', async () => {
		const list = build()
		await drain()

		list.search = 'SAVE20'
		await nextTick()
		await drain()

		expect(fetches.at(-1).orFilters).toEqual([
			['code', 'like', '%SAVE20%'],
			['description', 'like', '%SAVE20%'],
		])
	})

	it('searches from the first page after Load More, not the loaded range', async () => {
		const list = build()
		await drain()
		list.resource.data = new Array(13).fill({})

		list.loadMore()
		await drain()
		expect(fetches.at(-1).start).toBe(13)

		list.resource.data = new Array(26).fill({})
		list.search = 'SAVE20'
		await nextTick()
		await drain()

		// Without the reset this asks for 26 rows starting at 0: the loaded
		// range, which is what makes a match on row 40 unreachable.
		expect(fetches.at(-1)).toMatchObject({ start: 0, pageLength: 13 })
		expect(list.resource.start).toBe(0)
	})

	it('refetches from the first page after a delete', async () => {
		const list = build()
		await drain()
		list.resource.data = new Array(13).fill({})
		list.loadMore()
		await drain()
		expect(list.resource.start).toBe(13)

		list.resource.data = new Array(26).fill({})
		list.remove('SAVE20')
		await drain()

		// frappe-ui's own post-delete refetch keeps start, so page two gets
		// concatenated onto the rows already shown and the deleted row stays.
		expect(list.resource.start).toBe(0)
		expect(fetches.at(-1)).toMatchObject({ start: 0, pageLength: 13 })
	})

	it('does not skip the page a failed Load More asked for', async () => {
		const list = build()
		await drain()
		list.resource.data = new Array(13).fill({})
		list.loadMore()
		await drain()
		expect(list.resource.start).toBe(13)

		const original = list.resource.list.fetch
		list.resource.list.fetch = () => Promise.reject(new Error('offline'))
		await list.loadMore()
		list.resource.list.fetch = original

		// Back to the last page that actually landed. Left at 26, the next Load
		// More would ask for 39 and rows 26-38 would never be fetched.
		expect(list.resource.start).toBe(13)

		const before = fetches.length
		list.loadMore()
		await drain()
		expect(fetches.slice(before).map((fetch: any) => fetch.start)).toEqual([26])
	})

	it('drops the search a cached resource still carries from its last mount', async () => {
		const first = build({ cache: ['coupons'] })
		await drain()
		first.search = 'SAVE20'
		await nextTick()
		await drain()
		expect(first.resource.orFilters).not.toEqual([])

		// Reopening the panel gets the same cached resource back, and
		// createListResource returns it before applying any option, so the box
		// renders empty over a list that is still filtered.
		const second = build({ cache: ['coupons'] })
		await drain()

		expect(second.resource).toBe(first.resource)
		expect(second.search).toBe('')
		expect(second.resource.orFilters).toEqual([])
		expect(fetches.at(-1).orFilters).toEqual([])
	})

	it('never holds two queries in flight at once', async () => {
		const list = build()
		await drain()
		list.resource.data = new Array(13).fill({})

		list.loadMore()
		list.search = 'SAVE20'
		await nextTick()
		await issue()

		// Only the Load More is out. Holding the search back is the whole
		// guarantee: with both in flight, frappe-ui sequences nothing, so the
		// page-two response can land last and leave unfiltered rows under a
		// search term.
		expect(deferred).toHaveLength(1)
		expect(fetches.at(-1).start).toBe(13)

		await drain()

		expect(list.rows[0].servedFor).toEqual({
			start: 0,
			orFilters: [
				['code', 'like', '%SAVE20%'],
				['description', 'like', '%SAVE20%'],
			],
		})
	})
})

describe('useSettingsMethodResource', () => {
	it('drops a response superseded by a newer request', async () => {
		const list = useSettingsMethodResource({
			method: 'lms.lms.users.members.get_members',
			doctype: 'User',
		})

		// The construction-time auto reload is still in flight when the search
		// changes underneath it, leaving two calls outstanding.
		list.search = 'first'
		await Promise.resolve()
		await Promise.resolve()
		expect(methodCalls).toHaveLength(2)

		await landMethod([{ name: 'stale' }])
		expect(list.rows).toEqual([])

		await landMethod([{ name: 'fresh' }])
		expect(list.rows).toEqual([{ name: 'fresh' }])
	})

	it('keeps the rows and the next page when a page fails', async () => {
		const list = useSettingsMethodResource({
			method: 'lms.lms.users.members.get_members',
			doctype: 'User',
			pageLength: 5,
		})
		await landMethod(new Array(5).fill({ name: 'a' }))

		list.loadMore()
		await landMethod(null)
		expect(list.rows).toHaveLength(5)
		expect(list.hasNextPage).toBe(true)

		// The retry asks for the same page, not the one after it.
		list.loadMore()
		expect(methodCalls.at(-1)).toMatchObject({ start: 5 })

		list.reload()
		await landMethod(null)
		await landMethod(null)
		expect(list.rows).toHaveLength(5)
	})

	it('asks for a page once when Load More is clicked twice', async () => {
		const list = useSettingsMethodResource({
			method: 'lms.lms.users.members.get_members',
			doctype: 'User',
			pageLength: 5,
		})
		await landMethod(new Array(5).fill({ name: 'a' }))
		const before = methodCalls.length

		list.loadMore()
		list.loadMore()
		expect(methodCalls.length).toBe(before + 1)
	})
})

describe('list paging with refs', () => {
	afterEach(() => vi.unstubAllGlobals())

	// Questions, Quizzes and Assignments hand useList refs for start and limit.
	it('refetches from the start and limit refs it was given', async () => {
		vi.stubGlobal(
			'fetch',
			vi.fn(() =>
				Promise.resolve(
					new Response(JSON.stringify({ data: [], has_next_page: false }))
				)
			)
		)
		const start = ref(0)
		const limit = ref(24)
		const list = useList<{ name: string }>({
			doctype: 'LMS Question',
			start: start as unknown as number,
			limit: limit as unknown as number,
		})
		await flushPromises()
		list.next()
		await nextTick()
		await flushPromises()
		expect(start.value).toBe(24)

		start.value = 0
		limit.value = 60
		await nextTick()
		await flushPromises()
		const requested = vi.mocked(fetch).mock.calls.map(([url]) => {
			const params = new URL(String(url), 'http://x').searchParams
			return [params.get('start'), params.get('limit')]
		})
		expect(requested).toEqual([
			['0', '24'],
			['24', '24'],
			['0', '60'],
		])
	})

	it('reveals a whole list a page at a time, and keeps the page on reload', () => {
		const rows = ref([1, 2, 3, 4, 5])
		const paged = usePagedRows(() => rows.value, 2)
		expect([paged.visible.value, paged.hasNextPage.value]).toEqual([
			[1, 2],
			true,
		])
		paged.loadMore()
		paged.loadMore()
		expect([paged.visible.value, paged.hasNextPage.value]).toEqual([
			[1, 2, 3, 4, 5],
			false,
		])
		rows.value = [...rows.value]
		expect(paged.visible.value).toHaveLength(5)
		paged.reset()
		expect(paged.visible.value).toEqual([1, 2])
	})
})
