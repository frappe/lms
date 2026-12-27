import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { FrappeVue } from '@/data/sdk'
import { installFrappe, message, methodOf } from './helpers/frappe'

vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal()),
	useRouter: () => ({ push: vi.fn() }),
	useRoute: () => ({ hash: '#overview' }),
}))
vi.mock('@/composables/useCoursePickerItems', () => ({
	useCoursePickerItems: () => ({
		load: vi.fn(),
		byName: { value: {} },
		items: { value: [] },
		categories: { value: [] },
	}),
}))
vi.mock('@/composables/useFormRoute', () => ({
	useFormRoute: () => ({ close: vi.fn(), saveAndReplace: vi.fn() }),
}))

import BatchAssessmentList from '@/pages/Batches/components/overview/BatchAssessmentList.vue'
import BatchAssessmentAdd from '@/pages/Batches/components/overview/BatchAssessmentAdd.vue'
import { RUNS_PAUSED } from '@/pages/ProgrammingExercises/exerciseRunFlow'
import BatchCourseList from '@/pages/Batches/components/overview/BatchCourseList.vue'
import BatchSchedule from '@/pages/Batches/components/overview/BatchSchedule.vue'
import BatchFactsEditor from '@/pages/Batches/components/overview/BatchFactsEditor.vue'
import Assessments from '@/pages/Batches/components/Assessments.vue'
import BatchCourseForm from '@/pages/Forms/BatchCourseForm.vue'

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
			stubs: { 'router-link': true },
		},
	})
const sent = (method) => requests.filter((req) => methodOf(req) === method)
const body = (req) => JSON.parse(req.data)

const assessment = {
	name: 'a1',
	assessment_type: 'LMS Quiz',
	assessment_name: 'q1',
}

beforeEach(() => serve(() => message([])))

describe('the batch assessments on the overview', () => {
	it('reads them with GET and removes one with POST, then rereads', async () => {
		serve(() => message([assessment]))
		const wrapper = mountWith(BatchAssessmentList, { batchName: 'b1' })
		await flushPromises()
		const read = sent('lms.lms.batches.assessments.get_assessments')
		expect(read[0].method).toBe('GET')
		expect(wrapper.vm.rows).toEqual([assessment])
		wrapper.vm.removeAssessment(assessment)
		await flushPromises()
		const remove = sent(
			'lms.lms.batches.assessments.remove_batch_assessments'
		)
		expect(remove[0].method).toBe('POST')
		expect(body(remove[0])).toEqual({ batch: 'b1', assessments: ['a1'] })
		expect(
			sent('lms.lms.batches.assessments.get_assessments')
		).toHaveLength(2)
	})

	it('reads nothing for a batch not saved yet', async () => {
		mountWith(BatchAssessmentList, { draft: [] })
		await flushPromises()
		expect(requests).toHaveLength(0)
	})

	it('lists the choices with POST on open and inserts the picks', async () => {
		const wrapper = mountWith(BatchAssessmentAdd, {
			batchName: 'b1',
			added: [],
		})
		await flushPromises()
		expect(requests).toHaveLength(0)
		wrapper.vm.openPicker()
		await flushPromises()
		const lists = sent('frappe.client.get_list')
		// Quizzes and assignments. Exercises are listed too once runs are back on.
		expect(lists).toHaveLength(RUNS_PAUSED ? 2 : 3)
		expect(
			lists.some(
				(req) => body(req).doctype === 'LMS Programming Exercise'
			)
		).toBe(!RUNS_PAUSED)
		expect(lists.every((req) => req.method === 'POST')).toBe(true)
		await wrapper.vm.addAssessments(['LMS Quiz::q1'])
		const insert = sent('frappe.client.insert')
		expect(insert[0].method).toBe('POST')
		expect(body(insert[0]).doc).toMatchObject({
			doctype: 'LMS Assessment',
			parent: 'b1',
			assessment_name: 'q1',
		})
		expect(wrapper.emitted('added')).toHaveLength(1)
	})
})

describe('the assessments tab', () => {
	it('reads with GET and removes the selection with POST', async () => {
		serve(() => message([assessment]))
		const wrapper = mountWith(Assessments, { batch: 'b1' })
		await flushPromises()
		expect(
			sent('lms.lms.batches.assessments.get_assessments')[0].method
		).toBe('GET')
		const unselectAll = vi.fn()
		wrapper.vm.removeAssessments(new Set(['a1']), unselectAll)
		await flushPromises()
		const remove = sent(
			'lms.lms.batches.assessments.remove_batch_assessments'
		)
		expect(remove[0].method).toBe('POST')
		expect(body(remove[0]).assessments).toEqual(['a1'])
		expect(unselectAll).toHaveBeenCalled()
	})
})

describe('the batch courses on the overview', () => {
	it('reads them with GET in the student view asked for', async () => {
		mountWith(BatchCourseList, { batchName: 'b1', studentView: 'enrolled' })
		await flushPromises()
		const read = sent('lms.lms.batches.details.get_batch_courses')
		expect(read[0].method).toBe('GET')
		expect(read[0].params.get('student_view')).toBe('enrolled')
	})

	it('adds with an insert and removes with a delete, both POST', async () => {
		serve((req) =>
			methodOf(req) === 'frappe.client.insert'
				? message({ name: 'b1', people: [] })
				: message([])
		)
		const wrapper = mountWith(BatchCourseList, {
			batchName: 'b1',
			editable: true,
		})
		await flushPromises()
		await wrapper.vm.addCourses(['c1'])
		wrapper.vm.removeCourse({ name: 'c1', batch_course: 'bc1' })
		await flushPromises()
		expect(sent('frappe.client.insert')[0].method).toBe('POST')
		const remove = sent('frappe.client.delete')
		expect(remove[0].method).toBe('POST')
		expect(body(remove[0])).toEqual({
			doctype: 'Batch Course',
			name: 'bc1',
		})
	})

	it('rereads them after the add form inserts one', async () => {
		serve((req) =>
			message(
				methodOf(req) === 'lms.lms.batches.details.get_batch_details'
					? { can_change_instructors: true }
					: []
			)
		)
		mountWith(BatchCourseList, { batchName: 'b1' })
		const form = mountWith(BatchCourseForm, { batchName: 'b1' })
		await flushPromises()
		form.vm.course = 'c2'
		await form.vm.submit()
		await flushPromises()
		const insert = sent('frappe.client.insert')
		expect(insert[0].method).toBe('POST')
		expect(body(insert[0]).doc).toMatchObject({
			doctype: 'Batch Course',
			course: 'c2',
			parent: 'b1',
		})
		expect(sent('lms.lms.batches.details.get_batch_courses')).toHaveLength(
			2
		)
	})
})

describe('the batch schedule and facts', () => {
	it('reads the live classes with POST', async () => {
		mountWith(BatchSchedule, { batchName: 'b1' })
		await flushPromises()
		const read = sent('lms.lms.live_classes.classes.get_batch_live_classes')
		expect(read[0].method).toBe('POST')
		expect(JSON.parse(read[0].data).filters).toEqual({
			batch_name: 'b1',
		})
	})

	it('reads the timezones with POST', async () => {
		serve(() => message({ all_timezones: ['Asia/Kolkata'] }))
		const wrapper = mountWith(BatchFactsEditor, {
			doc: { people: [] },
			form: { isMissing: () => false },
		})
		await flushPromises()
		const read = sent('frappe.geo.country_info.get_country_timezone_info')
		expect(read[0].method).toBe('POST')
		expect(wrapper.vm.timezoneOptions).toEqual([
			{ label: 'Asia/Kolkata', value: 'Asia/Kolkata' },
		])
	})
})
