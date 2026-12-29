import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { flushPromises, shallowMount } from '@vue/test-utils'
import dayjs from 'dayjs'
import { installFrappe, message, methodOf } from './helpers/frappe'
import { withSetup as mountSetup } from './helpers/withSetup'
import { FrappeContextKey, FrappeVue } from '@/data/sdk'

vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal()),
	useRouter: () => ({ push: vi.fn() }),
	useRoute: () => ({ hash: '' }),
}))
vi.mock('@/stores/session', () => ({ sessionStore: () => ({ brand: {} }) }))
vi.mock('@/composables/useTabCategories', () => ({
	useTabCategories: () => ({
		categories: { data: [] },
		categoryOptions: ref([]),
		loadCategories: vi.fn(),
	}),
}))
vi.mock('@/composables/useFlowChanges', () => ({ useFlowChanges: vi.fn() }))

import { useBatchDetails } from '@/composables/useBatchForms'
import Batches from '@/pages/Batches/Batches.vue'
import BatchFeedback from '@/pages/Batches/components/BatchFeedback.vue'
import BatchOverlay from '@/pages/Batches/components/BatchOverlay.vue'
import Announcements from '@/pages/Batches/components/Announcements.vue'

let frappe
let requests
const serve = (respond) => ({ frappe, requests } = installFrappe(respond))
// This test's SDK.
const withSetup = (setup) =>
	mountSetup(setup, {
		[FrappeContextKey]: frappe,
	})
const calls = (method) =>
	requests.filter((req) => methodOf(req).startsWith(method))

const learner = { data: { name: 'ada@x.com', can_review_assessments: false } }
const mountWith = (component, props, user = learner) =>
	shallowMount(component, {
		props,
		global: {
			provide: { $user: user, $dayjs: dayjs },
			mocks: { __: globalThis.__ },
			stubs: { 'router-view': true },
			plugins: [[FrappeVue, frappe]],
		},
	})

describe('useBatchDetails', () => {
	it('reads the batch with GET and follows the name', async () => {
		serve((req) =>
			message({ name: req.params.get('batch'), title: 'Cohort' })
		)
		const name = ref('b1')
		const batch = withSetup(() => useBatchDetails(() => name.value))
		expect(batch.fetched).toBe(false)
		await flushPromises()
		expect(requests[0].method).toBe('GET')
		expect(batch.data?.name).toBe('b1')
		expect(batch.fetched).toBe(true)
		name.value = 'b2'
		await flushPromises()
		expect(batch.data?.name).toBe('b2')
	})

	it('reports a failed load as an error', async () => {
		serve(() => ({ status: 404, data: { exc_type: 'DoesNotExistError' } }))
		const batch = withSetup(() => useBatchDetails(() => 'gone'))
		await flushPromises()
		expect(batch.data).toBeNull()
		expect(batch.error?.httpStatus).toBe(404)
	})
})

describe('the batch list', () => {
	beforeEach(() => {
		serve((req) =>
			methodOf(req).endsWith('get_batch_count')
				? message(30)
				: message(
						Array.from({ length: 24 }, (_, i) => ({
							name: `b${i}`,
						}))
				  )
		)
	})

	it('reads a page of batches and the count with POST, then grows on load more', async () => {
		const wrapper = mountWith(Batches, {})
		await flushPromises()
		const list = calls('lms.lms.catalog.batches.get_batches')
		expect(list).toHaveLength(1)
		expect(list[0].method).toBe('POST')
		expect(JSON.parse(list[0].data).limit_page_length).toBe(24)
		expect(JSON.parse(list[0].data).filters).toMatchObject({
			enrolled: 1,
		})
		expect(calls('lms.lms.catalog.batches.get_batch_count')[0].method).toBe(
			'POST'
		)
		const page = wrapper.findComponent({ name: 'ListPage' })
		expect(page.props('totalCount')).toBe(30)
		expect(page.props('hasNextPage')).toBe(true)
		page.vm.$emit('loadMore')
		await flushPromises()
		const next = calls('lms.lms.catalog.batches.get_batches').at(-1)
		expect(next.method).toBe('POST')
		expect(JSON.parse(next.data).start).toBe(24)
		expect(JSON.parse(next.data).limit_page_length).toBe(24)
		expect(page.props('rows')).toHaveLength(48)
	})

	it('rereads the seats left when opened right after a batch reload', async () => {
		const list = mountWith(Batches, {})
		await flushPromises()
		list.unmount()
		const batch = withSetup(() => useBatchDetails(() => 'b1'))
		await batch.reload()
		mountWith(Batches, {})
		await flushPromises()
		expect(calls('lms.lms.catalog.batches.get_batches')).toHaveLength(2)
	})
})

describe('batch feedback', () => {
	it('reads the own feedback with GET and submits with POST', async () => {
		serve((req) =>
			methodOf(req).endsWith('get_own_feedback')
				? message(null)
				: message({})
		)
		const wrapper = mountWith(BatchFeedback, { batch: 'b1' })
		await flushPromises()
		const read = calls(
			'lms.lms.doctype.lms_batch_feedback.lms_batch_feedback.get_own_feedback'
		)
		expect(read[0].method).toBe('GET')
		wrapper.vm.submitFeedback()
		await flushPromises()
		const save = calls(
			'lms.lms.doctype.lms_batch_feedback.lms_batch_feedback.submit_feedback'
		)
		expect(save[0].method).toBe('POST')
		expect(JSON.parse(save[0].data)).toMatchObject({ batch: 'b1' })
		expect(wrapper.vm.readOnly).toBe(true)
	})

	it('does not read feedback for staff', async () => {
		serve(() => message(null))
		mountWith(
			BatchFeedback,
			{ batch: 'b1' },
			{ data: { name: 'x', can_review_assessments: true } }
		)
		await flushPromises()
		expect(requests).toHaveLength(0)
	})
})

describe('self enrollment in a batch', () => {
	it('enrolls with POST and reloads the batch', async () => {
		serve(() => message({}))
		const batch = { data: { name: 'b1' }, reload: vi.fn() }
		const wrapper = mountWith(BatchOverlay, { batch })
		wrapper.vm.enrollInBatch()
		await flushPromises()
		expect(requests[0].method).toBe('POST')
		expect(methodOf(requests[0])).toBe(
			'lms.lms.doctype.lms_batch_enrollment.lms_batch_enrollment.enroll_in_batch'
		)
		expect(batch.reload).toHaveBeenCalled()
	})
})

describe('batch announcements', () => {
	it('reads the announcements with GET', async () => {
		serve(() => message([{ name: 'c1' }]))
		const wrapper = mountWith(Announcements, {
			batch: { data: { name: 'b1' } },
		})
		await flushPromises()
		await nextTick()
		expect(requests[0].method).toBe('GET')
		expect(requests[0].params.get('batch')).toBe('b1')
		expect(wrapper.vm.announcements).toEqual([{ name: 'c1' }])
	})
})
