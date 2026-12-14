import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest, MockResponse } from './helpers/frappe'
import { withSetup as mountSetup } from './helpers/withSetup'
import { swrvCacheInjectionKey } from 'swrv'
import { FrappeContextKey } from '@/data/sdk'
import type { FrappeConfig } from '@/data/sdk'

const { toast, push } = vi.hoisted(() => ({
	toast: { success: vi.fn(), warning: vi.fn(), error: vi.fn() },
	push: vi.fn(),
}))

vi.mock('frappe-ui', () => ({
	toast,
	dialog: {
		confirm: ({ actions }: { actions: { onClick: Function }[] }) =>
			actions[0].onClick({ close: vi.fn() }),
	},
}))
vi.mock('vue-router', () => ({
	useRouter: () => ({ push }),
	useRoute: () => ({ hash: '' }),
}))
vi.mock('@/utils', () => ({
	getMetaInfo: () => Promise.resolve(),
	updateMetaInfo: vi.fn(),
}))

import { useBatchForm } from '@/pages/Batches/composables/useBatchForm'
import { useBatchManage } from '@/pages/Batches/composables/useBatchManage'
import { useBatchDraft } from '@/pages/Batches/composables/useBatchDraft'

const BATCH = {
	name: 'b1',
	title: 'Cohort 1',
	category: 'Engineering',
	description: 'For new devs',
	batch_details: '<p>Weekly</p>',
	start_date: '2026-12-01',
	end_date: '2026-12-20',
	start_time: '9:30:00',
	end_time: '17:00:00',
	timezone: 'Asia/Kolkata',
	...Object.fromEntries(
		[
			'published',
			'paid_batch',
			'allow_self_enrollment',
			'allow_late_enrollment',
			'certification',
			'evaluation',
			'enable_country_prices',
		].map((flag) => [flag, 0])
	),
	courses: [{ course: 'c1' }],
	instructors: [{ instructor: 'ada' }],
	people: [{ member: 'ada', role: 'Editor' }],
}

let frappe: FrappeConfig
let requests: MockRequest[]
let answer: (req: MockRequest) => MockResponse | Promise<MockResponse>

beforeEach(() => {
	vi.clearAllMocks()
	answer = (req) =>
		req.method === 'PUT'
			? { data: { data: { ...BATCH, ...JSON.parse(req.data) } } }
			: { data: { data: structuredClone(BATCH) } }
	;({ frappe, requests } = installFrappe((req) => answer(req)))
})

// Provides this test's SDK, so swrv keeps its cache instead of the global one.
const withSetup = <T>(setup: () => T): T =>
	mountSetup(setup, {
		[FrappeContextKey]: frappe,
		[swrvCacheInjectionKey]: frappe.cache,
	})

describe('the batch form', () => {
	const batch = { data: null, loading: false, fetched: true, reload: vi.fn() }
	const open = async () => {
		const form = withSetup(() =>
			useBatchForm(
				() => 'b1',
				batch,
				() => true
			)
		)
		await flushPromises()
		return form
	}

	it('reads the doc, and is clean on load, dirty on an edit and clean once it is put back', async () => {
		const form = await open()
		expect(requests[0].url).toBe('/api/resource/LMS Batch/b1')
		expect(form.isDirty.value).toBe(false)
		form.doc.value!.title = 'Cohort 2'
		await nextTick()
		expect(form.isDirty.value).toBe(true)
		form.doc.value!.title = 'Cohort 1'
		await nextTick()
		expect(form.isDirty.value).toBe(false)
	})

	it('saves only the changed fields, never a time it only padded', async () => {
		const form = await open()
		expect(form.doc.value!.start_time).toBe('09:30')
		form.doc.value!.title = 'Cohort 2'
		form.instructors.value = ['ada', 'cora']
		expect(await form.submit()).toBe(true)
		const save = requests.find((req) => req.method === 'PUT')!
		expect(save.url).toBe('/api/resource/LMS Batch/b1')
		expect(JSON.parse(save.data)).toEqual({
			title: 'Cohort 2',
			people: [
				{ member: 'ada', role: 'Editor' },
				{ member: 'cora', role: 'Editor' },
			],
		})
		expect(batch.reload).toHaveBeenCalled()
		await flushPromises()
		expect(form.isDirty.value).toBe(false)
	})

	it('does not save before the server has answered', async () => {
		answer = () => new Promise(() => {})
		const form = withSetup(() =>
			useBatchForm(
				() => 'b1',
				batch,
				() => true
			)
		)
		expect(await form.submit()).toBe(false)
		expect(toast.warning).toHaveBeenCalled()
		expect(requests.some((req) => req.method === 'PUT')).toBe(false)
	})

	it('does not load the doc for a learner', async () => {
		withSetup(() =>
			useBatchForm(
				() => 'b1',
				batch,
				() => false
			)
		)
		await flushPromises()
		expect(requests).toHaveLength(0)
	})
})

describe('managing a batch', () => {
	const batch = {
		data: { name: 'b1', published: 0 },
		loading: false,
		fetched: true,
		reload: vi.fn(),
	}

	it('publishes through set_value with POST and reloads the batch', async () => {
		answer = () => message({})
		const manage = withSetup(() => useBatchManage(batch as never))
		manage.togglePublish()
		await flushPromises()
		expect(requests[0].method).toBe('POST')
		expect(methodOf(requests[0])).toBe('frappe.client.set_value')
		expect(JSON.parse(requests[0].data)).toMatchObject({
			name: 'b1',
			fieldname: 'published',
			value: 1,
		})
		expect(batch.reload).toHaveBeenCalled()
	})

	it('deletes with POST and leaves for the list', async () => {
		answer = () => message(null)
		const manage = withSetup(() => useBatchManage(batch as never))
		manage.deleteBatch()
		await flushPromises()
		expect(requests[0].method).toBe('POST')
		expect(methodOf(requests[0])).toBe(
			'lms.lms.doctype.lms_batch.lms_batch.delete_batch'
		)
		expect(push).toHaveBeenCalledWith({ name: 'Batches' })
	})
})

describe('a new batch', () => {
	it('inserts with POST and resolves the name', async () => {
		answer = () => message({ name: 'b9' })
		const onCreated = vi.fn()
		const draft = withSetup(() => useBatchDraft(onCreated, 'INR'))
		Object.assign(draft.doc.value!, {
			title: 'Cohort',
			description: 'x',
			batch_details: '<p>x</p>',
			category: 'Code',
			start_date: '2026-12-01',
			end_date: '2026-12-20',
			start_time: '09:00',
			end_time: '10:00',
		})
		draft.instructors.value = ['ada']
		expect(await draft.submit()).toBe(true)
		expect(requests[0].method).toBe('POST')
		expect(methodOf(requests[0])).toBe('frappe.client.insert')
		expect(onCreated).toHaveBeenCalledWith('b9')
	})
})
