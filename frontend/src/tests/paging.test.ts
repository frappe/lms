import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, nextTick, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { installFrappe } from './helpers/frappe'
import type { MockRequest, MockResponse } from './helpers/frappe'

import { useList } from '@/data'
import { usePagedRows } from '@/composables/usePagedRows'
import {
	reloadSettingsLists,
	useSettingsListResource,
	useSettingsMethodResource,
} from '@/composables/useSettingsListResource'

let requests: MockRequest[]
let pending: Array<(res: MockResponse) => void>

const paramsOf = (req: MockRequest): Record<string, any> => {
	if (!(req.params instanceof URLSearchParams)) return req.params
	const params: Record<string, string> = {}
	req.params.forEach((value, key) => (params[key] = value))
	return params
}

/** Every response waits for the test to land it, oldest first. */
beforeEach(() => {
	pending = []
	;({ requests } = installFrappe(
		() => new Promise<MockResponse>((resolve) => pending.push(resolve))
	))
})

const land = async (body: unknown) => {
	await flushPromises()
	pending.shift()?.({ data: body })
	await flushPromises()
}

const inScope = <T>(fn: () => T): T => effectScope().run(fn) as T

describe('useSettingsListResource', () => {
	const build = () =>
		inScope(() =>
			useSettingsListResource({
				doctype: 'LMS Coupon',
				fields: ['name', 'code'],
				searchFields: ['code', 'description'],
				orderBy: 'issued_on desc, creation desc',
			})
		)
	const lastList = () => paramsOf(requests.at(-1)!)
	const page = (size: number) => ({ data: new Array(size).fill({}) })

	it('reads the first page through GET with the given order', async () => {
		build()
		await flushPromises()
		expect(requests.at(-1)).toMatchObject({
			method: 'GET',
			url: '/api/resource/LMS Coupon',
		})
		expect(lastList()).toMatchObject({
			limit: 13,
			order_by: 'issued_on desc, creation desc',
		})
	})

	it('sends a search to the server as an OR over every search field', async () => {
		const list = build()
		await land(page(0))

		list.search = 'SAVE20'
		await flushPromises()

		expect(JSON.parse(lastList().or_filters)).toEqual([
			['code', 'like', '%SAVE20%'],
			['description', 'like', '%SAVE20%'],
		])
	})

	it('searches from the first page after Load More', async () => {
		const list = build()
		await land(page(13))
		expect(list.hasNextPage).toBe(true)

		list.loadMore()
		await flushPromises()
		expect(lastList().limit).toBe(26)
		await land(page(26))

		list.search = 'SAVE20'
		await flushPromises()
		expect(lastList().limit).toBe(13)
	})

	it('deletes through frappe.client.delete and refetches the first page', async () => {
		const list = build()
		await land(page(13))
		list.loadMore()
		await land(page(20))
		expect(list.hasNextPage).toBe(false)

		const onSuccess = vi.fn()
		const removed = list.remove('SAVE20', { onSuccess })
		await flushPromises()
		expect(requests.at(-1)).toMatchObject({
			method: 'POST',
			url: '/api/method/frappe.client.delete',
		})
		await land({ message: null })
		expect(lastList().limit).toBe(13)
		await land(page(12))
		await removed
		expect(onSuccess).toHaveBeenCalled()
		expect(list.rows).toHaveLength(12)
	})

	it('narrows by the applied filters, from the first page', async () => {
		const list = build()
		await land(page(13))
		list.loadMore()
		await land(page(26))

		list.applyFilters({ enabled: 1 })
		await flushPromises()
		expect(lastList()).toMatchObject({
			filters: JSON.stringify({ enabled: 1 }),
			limit: 13,
		})
	})

	it('refetches every open list of a doctype', async () => {
		build()
		await land(page(1))
		const before = requests.length
		reloadSettingsLists('LMS Coupon')
		await flushPromises()
		expect(requests.length).toBe(before + 1)
	})
})

describe('useSettingsMethodResource', () => {
	const build = (pageLength?: number) =>
		useSettingsMethodResource({
			method: 'lms.lms.users.members.get_members',
			doctype: 'User',
			pageLength,
		})
	const rows = (count: number) => ({
		message: new Array(count).fill({ name: 'a' }),
	})

	it('reads pages through GET', async () => {
		build()
		await flushPromises()
		expect(requests[0].method).toBe('GET')
		expect(paramsOf(requests[0])).toEqual({ search: '', start: '0' })
	})

	it('drops a response superseded by a newer request', async () => {
		const list = build()

		// The construction-time reload is still in flight when the search
		// changes underneath it, leaving two calls outstanding.
		list.search = 'first'
		await flushPromises()
		expect(requests).toHaveLength(2)

		await land({ message: [{ name: 'stale' }] })
		expect(list.rows).toEqual([])

		await land({ message: [{ name: 'fresh' }] })
		expect(list.rows).toEqual([{ name: 'fresh' }])
	})

	it('keeps the rows and the next page when a page fails', async () => {
		vi.spyOn(console, 'error').mockImplementation(() => {})
		const list = build(5)
		await flushPromises()
		await land(rows(5))

		list.loadMore()
		await flushPromises()
		pending.shift()?.({ status: 500, data: {} })
		await flushPromises()
		expect(list.rows).toHaveLength(5)
		expect(list.hasNextPage).toBe(true)

		// The retry asks for the same page, not the one after it.
		list.loadMore()
		await flushPromises()
		expect(paramsOf(requests.at(-1)!)).toMatchObject({ start: '5' })
	})

	it('asks for a page once when Load More is clicked twice', async () => {
		const list = build(5)
		await flushPromises()
		await land(rows(5))
		const before = requests.length

		list.loadMore()
		list.loadMore()
		await flushPromises()
		expect(requests.length).toBe(before + 1)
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
