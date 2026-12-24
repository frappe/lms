import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { FrappeVue } from '@/data/sdk'
import { installFrappe, message, methodOf } from './helpers/frappe'

vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal()),
	useRouter: () => ({ push: vi.fn() }),
	useRoute: () => ({ hash: '#dashboard' }),
}))
vi.mock('@/data/can', () => ({
	useCan: () => ({ data: { value: true } }),
	can: () => true,
	resetPermissions: () => {},
}))
vi.mock('@/composables/useFormRoute', () => ({
	useFormRoute: () => ({ close: vi.fn(), saveAndReplace: vi.fn() }),
}))

import StudentPicker from '@/components/Enrollment/StudentPicker.vue'
import EnrollStudentsForm from '@/components/Enrollment/EnrollStudentsForm.vue'
import EnrollPaymentPanel from '@/components/Enrollment/EnrollPaymentPanel.vue'
import BatchStudentForm from '@/pages/Forms/BatchStudentForm.vue'

let frappe
let requests
const serve = (respond) => ({ frappe, requests } = installFrappe(respond))
const mountWith = (component, props) =>
	shallowMount(component, {
		props,
		global: {
			plugins: [[FrappeVue, frappe]],
			provide: {
				$user: {
					data: {
						name: 'ada',
						can_manage_all_records: true,
						can_publish: true,
						can_manage_learning: true,
					},
				},
			},
			mocks: { __: globalThis.__ },
		},
	})
const sent = (method) => requests.filter((req) => methodOf(req) === method)
const body = (req) => JSON.parse(req.data)

const result = { added: ['a@x.com'], upgraded: [], emails: [], errors: [] }

beforeEach(() => serve(() => message(result)))

describe('picking students', () => {
	it('searches with POST when the list first opens', async () => {
		serve(() => message([{ value: 'ada', label: 'Ada', email: 'a@x.com' }]))
		const wrapper = mountWith(StudentPicker, {
			enrollDoctype: 'LMS Batch',
			enrollDocname: 'b1',
			includeEnrolled: false,
		})
		wrapper.vm.onOpen(true)
		await flushPromises()
		const search = sent(
			'lms.lms.bulk_enrollment.preview.search_users_to_enroll'
		)
		expect(search[0].method).toBe('POST')
		expect(body(search[0])).toMatchObject({
			txt: '',
			enroll_doctype: 'LMS Batch',
			enroll_docname: 'b1',
		})
		expect(wrapper.vm.options.map((row) => row.value)).toEqual(['ada'])
	})
})

describe('enrolling students', () => {
	const enroll = async (target) => {
		const wrapper = mountWith(EnrollStudentsForm, {
			target,
			refusal: '',
			loading: false,
		})
		wrapper.vm.members = ['a@x.com']
		await flushPromises()
		wrapper.vm.enroll()
		await flushPromises()
		return wrapper
	}

	it('adds students to a batch with POST', async () => {
		const wrapper = await enroll({
			doctype: 'LMS Batch',
			name: 'b1',
			paidKind: null,
			priceLabel: null,
		})
		const add = sent('lms.lms.bulk_enrollment.batch.add_students_to_batch')
		expect(add[0].method).toBe('POST')
		expect(body(add[0])).toEqual({ batch: 'b1', members: '["a@x.com"]' })
		expect(wrapper.emitted('enrolled')[0][0].added).toEqual(['a@x.com'])
	})

	it('enrolls students in a course with POST', async () => {
		await enroll({
			doctype: 'LMS Course',
			name: 'c1',
			paidKind: null,
			priceLabel: null,
		})
		const add = sent(
			'lms.lms.bulk_enrollment.course.enroll_students_in_course'
		)
		expect(add[0].method).toBe('POST')
		expect(body(add[0])).toMatchObject({ course: 'c1' })
	})

	it('previews a paid enrollment with POST', async () => {
		serve(() =>
			message({
				rows: [
					{
						member: 'a@x.com',
						full_name: null,
						user_image: null,
						status: 'new',
						linkable_payments: [],
					},
				],
				seats_left: null,
				amount: 100,
				currency: 'INR',
			})
		)
		const wrapper = mountWith(EnrollStudentsForm, {
			target: {
				doctype: 'LMS Batch',
				name: 'b1',
				paidKind: 'batch',
				priceLabel: null,
			},
			refusal: '',
			loading: false,
		})
		await flushPromises()
		wrapper.vm.members = ['a@x.com']
		await flushPromises()
		const preview = sent(
			'lms.lms.bulk_enrollment.preview.get_bulk_enrollment_preview'
		)
		expect(preview[0].method).toBe('POST')
		expect(body(preview[0])).toMatchObject({
			doctype: 'LMS Batch',
			docname: 'b1',
			members: '["a@x.com"]',
		})
		expect(wrapper.vm.rows.map((row) => row.member)).toEqual(['a@x.com'])
	})

	it('reads a picked address with POST', async () => {
		serve(() => message({ address_line1: '1 Main St', city: 'Pune' }))
		const wrapper = mountWith(EnrollPaymentPanel, {
			rows: [],
			total: 0,
			showBack: false,
			common: true,
			defaults: {
				amount: 1,
				currency: 'INR',
				source: null,
				address: null,
			},
			choices: {},
			overrides: {},
		})
		await wrapper.vm.pickAddress('ADDR-1')
		const read = sent('frappe.client.get_value')
		expect(read[0].method).toBe('POST')
		expect(body(read[0])).toMatchObject({
			doctype: 'Address',
			filters: 'ADDR-1',
		})
		const [defaults] = wrapper.emitted('update:defaults').at(-1)
		expect(defaults.address.name).toBe('ADDR-1')
	})
})

describe('the enroll form of a batch', () => {
	it('rereads the batch and the dashboard counts once students are enrolled', async () => {
		serve(() => message({ name: 'b1', can_manage: true }))
		const wrapper = mountWith(BatchStudentForm, { batchName: 'b1' })
		await flushPromises()
		wrapper.vm.onEnrolled()
		await flushPromises()
		expect(sent('lms.lms.batches.details.get_batch_details')).toHaveLength(
			2
		)
	})
})
