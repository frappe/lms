import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, shallowMount } from '@vue/test-utils'
import { FrappeVue } from '@/data/sdk'
import dayjs from '@/utils/dayjs'
import { installFrappe, message, methodOf } from './helpers/frappe'

const { toast, close } = vi.hoisted(() => ({
	toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
	close: vi.fn(),
}))

vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal()),
	toast,
	dialog: {
		confirm: ({ actions }) => actions[0].onClick({ close: vi.fn() }),
	},
	usePageMeta: vi.fn(),
}))
vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal()),
	useRouter: () => ({ push: vi.fn() }),
	useRoute: () => ({ hash: '#classes' }),
}))
vi.mock('@/composables/useFormRoute', () => ({
	useFormRoute: () => ({ close, saveAndReplace: vi.fn() }),
}))
vi.mock('@/stores/session', () => ({ sessionStore: () => ({ brand: {} }) }))

import LiveClass from '@/pages/Batches/components/LiveClass.vue'
import LiveClassForm from '@/pages/Forms/LiveClassForm.vue'
import LiveClassAttendance from '@/components/Modals/LiveClassAttendance.vue'
import EvaluationModal from '@/components/Modals/EvaluationModal.vue'
import UpcomingEvaluations from '@/components/UpcomingEvaluations.vue'
import Event from '@/components/Modals/Event.vue'
import FeedbackModal from '@/components/Modals/FeedbackModal.vue'
import CertifiedParticipants from '@/pages/CertifiedParticipants.vue'
import BulkCertificatesForm from '@/pages/Forms/BulkCertificatesForm.vue'
import AnnouncementForm from '@/pages/Forms/AnnouncementForm.vue'

let frappe
let requests
const serve = (respond) => ({ frappe, requests } = installFrappe(respond))
const moderator = { data: { name: 'ada', is_moderator: true } }
const mountWith = (component, props, user = moderator) =>
	shallowMount(component, {
		props,
		global: {
			plugins: [[FrappeVue, frappe]],
			provide: { $user: user, $dayjs: dayjs },
			mocks: { __: globalThis.__ },
			stubs: { 'router-link': true },
		},
	})
const sent = (method) => requests.filter((req) => methodOf(req) === method)
const body = (req) => JSON.parse(req.data)
const answer = (byMethod, fallback = []) =>
	serve((req) => message(byMethod[methodOf(req)] ?? fallback))

const LIST =
	'lms.lms.doctype.lms_live_class.lms_live_class.get_batch_live_classes'
const UPCOMING =
	'lms.lms.doctype.lms_certificate_request.lms_certificate_request.get_upcoming_evaluations'

beforeEach(() => {
	vi.clearAllMocks()
	serve(() => message([]))
})

describe('live classes', () => {
	it('lists them with GET and retries invites with POST, then rereads', async () => {
		answer({ 'lms.lms.live_classes.invites.retry_invites': true })
		const wrapper = mountWith(LiveClass, {
			batch: { data: { name: 'b1' } },
		})
		await flushPromises()
		expect(sent(LIST)[0].method).toBe('GET')
		wrapper.vm.retryClassInvites({ name: 'lc1' })
		expect(wrapper.vm.isRetrying({ name: 'lc1' })).toBe(true)
		await flushPromises()
		const retry = sent('lms.lms.live_classes.invites.retry_invites')
		expect(retry[0].method).toBe('POST')
		expect(body(retry[0])).toEqual({ live_class: 'lc1' })
		expect(toast.success).toHaveBeenCalled()
		expect(sent(LIST)).toHaveLength(2)
	})

	it('schedules a class with POST and rereads the class list', async () => {
		answer({
			'lms.lms.batches.details.get_batch_details': {
				name: 'b1',
				can_schedule_classes: true,
				conferencing_provider: 'Zoom',
				zoom_account: 'z1',
			},
		})
		mountWith(LiveClass, { batch: { data: { name: 'b1' } } })
		const form = mountWith(LiveClassForm, { batchName: 'b1' })
		await flushPromises()
		Object.assign(form.vm.liveClass, {
			title: 'Kickoff',
			date: dayjs().add(2, 'day').format('YYYY-MM-DD'),
			time: '10:00',
			duration: '60',
			timezone: 'Asia/Kolkata',
		})
		await form.vm.submitLiveClass()
		await flushPromises()
		const schedule = sent(
			'lms.lms.doctype.lms_batch.lms_batch.schedule_live_class'
		)
		expect(schedule[0].method).toBe('POST')
		expect(body(schedule[0])).toMatchObject({
			batch: 'b1',
			title: 'Kickoff',
		})
		expect('host' in body(schedule[0])).toBe(false)
		expect(close).toHaveBeenCalled()
		expect(sent(LIST)).toHaveLength(2)
	})

	it('reads the attendance of a class from the participant list', async () => {
		serve(() => ({ data: { data: [{ name: 'p1' }] } }))
		const wrapper = mountWith(LiveClassAttendance, {
			live_class: { name: 'lc1', title: 'Kickoff' },
		})
		await flushPromises()
		expect(requests[0].method).toBe('GET')
		expect(requests[0].url).toBe('/api/resource/LMS Live Class Participant')
		expect(requests[0].params.limit).toBe(10000)
		expect(wrapper.vm.participants.data).toEqual([{ name: 'p1' }])
	})
})

describe('evaluations', () => {
	const courses = [{ course: 'c1', title: 'Python', has_evaluator: true }]

	it('lists upcoming evaluations with POST and cancels one with POST', async () => {
		answer({ [UPCOMING]: [{ name: 'r1' }] })
		const wrapper = mountWith(UpcomingEvaluations, { batch: 'b1', courses })
		await flushPromises()
		const read = sent(UPCOMING)
		expect(read[0].method).toBe('POST')
		expect(body(read[0])).toEqual({ courses: ['c1'], batch: 'b1' })
		wrapper.vm.cancelEvaluation({ name: 'r1' })
		await flushPromises()
		const cancel = sent(
			'lms.lms.doctype.lms_certificate_request.lms_certificate_request.cancel_evaluation'
		)
		expect(cancel[0].method).toBe('POST')
		expect(sent(UPCOMING)).toHaveLength(2)
	})

	it('reads slots with GET for the course and requests one with POST', async () => {
		mountWith(UpcomingEvaluations, { batch: 'b1', courses })
		const modal = mountWith(EvaluationModal, { batch: 'b1', courses })
		await flushPromises()
		expect(
			sent(
				'lms.lms.doctype.evaluator_schedule.evaluator_schedule.get_schedule'
			)
		).toHaveLength(0)
		modal.vm.getCourses()
		await flushPromises()
		const slots = sent(
			'lms.lms.doctype.evaluator_schedule.evaluator_schedule.get_schedule'
		)
		expect(slots[0].method).toBe('GET')
		expect(slots[0].params.get('course')).toBe('c1')
		modal.vm.saveSlot({
			date: '2026-12-20',
			start_time: '10:00',
			end_time: '11:00',
		})
		const done = vi.fn()
		await modal.vm.submitEvaluation(done)
		await flushPromises()
		const request = sent(
			'lms.lms.doctype.lms_certificate_request.lms_certificate_request.request_evaluation'
		)
		expect(request[0].method).toBe('POST')
		expect(done).toHaveBeenCalled()
		expect(sent(UPCOMING)).toHaveLength(2)
	})

	it('loads the outcome with GET on open and grades and certifies with POST', async () => {
		answer(
			{
				'lms.lms.doctype.lms_certificate_request.lms_certificate_request.get_evaluation_outcome':
					{ evaluation: {}, certificate: null },
				'lms.lms.certificates.issuing.get_default_template': 'Default',
				'lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation.grade_evaluation':
					'EV-1',
				'lms.lms.doctype.lms_certificate.lms_certificate.issue_certificate':
					'CERT-1',
			},
			[]
		)
		const event = {
			name: 'r1',
			evaluator: 'ada',
			date: '2026-12-20',
			start_time: '10:00',
		}
		const wrapper = mountWith(Event, { event, modelValue: false })
		await wrapper.setProps({ modelValue: true })
		await flushPromises()
		const reads = [
			'lms.lms.doctype.lms_certificate_request.lms_certificate_request.get_evaluation_outcome',
			'lms.lms.doctype.lms_certificate_request.lms_certificate_request.get_evaluation_attempts',
			'lms.lms.certificates.issuing.get_default_template',
		]
		for (const read of reads) expect(sent(read)[0].method).toBe('GET')
		expect(wrapper.vm.certificate.template).toBe('Default')
		wrapper.vm.evaluation.status = 'Pass'
		wrapper.vm.saveEvaluation()
		await flushPromises()
		wrapper.vm.saveCertificate()
		await flushPromises()
		const grade = sent(
			'lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation.grade_evaluation'
		)
		expect(grade[0].method).toBe('POST')
		expect(body(grade[0])).toMatchObject({ request: 'r1', status: 'Pass' })
		expect(wrapper.vm.evaluation.name).toBe('EV-1')
		const issue = sent(
			'lms.lms.doctype.lms_certificate.lms_certificate.issue_certificate'
		)
		expect(issue[0].method).toBe('POST')
		expect(wrapper.vm.certificate.name).toBe('CERT-1')
	})
})

describe('feedback', () => {
	it('reads a page of responses with GET when opened', async () => {
		answer({
			'lms.lms.dashboard.batch.get_batch_feedback_list': [{ name: 'f1' }],
		})
		const wrapper = mountWith(FeedbackModal, {
			modelValue: false,
			config: {
				title: 'Feedback',
				url: 'lms.lms.dashboard.batch.get_batch_feedback_list',
				params: { batch: 'b1' },
				cards: [],
				scores: [],
				labels: {},
			},
			summary: { responses: 1, low_responses: 0 },
		})
		await wrapper.setProps({ modelValue: true })
		await flushPromises()
		const read = sent('lms.lms.dashboard.batch.get_batch_feedback_list')
		expect(read[0].method).toBe('GET')
		expect(read[0].params.get('batch')).toBe('b1')
		expect(read[0].params.get('page_length')).toBe('20')
		expect(wrapper.vm.rows).toEqual([{ name: 'f1' }])
		expect(wrapper.vm.listLoading).toBe(false)
	})
})

describe('certified members', () => {
	it('pages with GET by start, counts with POST and lists categories with GET', async () => {
		const page = Array.from({ length: 24 }, (_, i) => ({
			username: `u${i}`,
		}))
		answer({
			'lms.lms.certificates.directory.get_certified_participants': page,
			'lms.lms.certificates.directory.get_count_of_certified_members': 30,
			'lms.lms.certificates.directory.get_certification_categories': [
				{ label: 'Python', value: 'Python' },
			],
		})
		const wrapper = mountWith(CertifiedParticipants, {})
		await flushPromises()
		const list = sent(
			'lms.lms.certificates.directory.get_certified_participants'
		)
		expect(list[0].method).toBe('GET')
		expect(list[0].params.get('start')).toBe('0')
		expect(
			sent(
				'lms.lms.certificates.directory.get_count_of_certified_members'
			)[0].method
		).toBe('POST')
		expect(
			sent(
				'lms.lms.certificates.directory.get_certification_categories'
			)[0].method
		).toBe('GET')
		expect(wrapper.vm.memberCount).toBe(30)
		expect(wrapper.vm.categoryOptions).toHaveLength(2)
		await wrapper.vm.loadMoreParticipants()
		const next = sent(
			'lms.lms.certificates.directory.get_certified_participants'
		).at(-1)
		expect(next.params.get('start')).toBe('24')
		expect(wrapper.vm.rows).toHaveLength(48)
	})
})

describe('batch forms that send', () => {
	const certifiable = {
		name: 'b1',
		can_manage: true,
		certification: 1,
		student_count: 2,
	}

	it('generates certificates with POST', async () => {
		answer({
			'lms.lms.batches.details.get_batch_details': certifiable,
			'lms.lms.doctype.lms_certificate.lms_certificate.generate_batch_certificates':
				{ errors: [] },
		})
		const wrapper = mountWith(BulkCertificatesForm, { batchName: 'b1' })
		await flushPromises()
		await wrapper.vm.generateCertificates()
		const generate = sent(
			'lms.lms.doctype.lms_certificate.lms_certificate.generate_batch_certificates'
		)
		expect(generate[0].method).toBe('POST')
		expect(body(generate[0]).batch).toBe('b1')
		expect(toast.success).toHaveBeenCalled()
		expect(close).toHaveBeenCalled()
	})

	it('sends an announcement with POST', async () => {
		answer({ 'lms.lms.batches.details.get_batch_details': certifiable })
		const wrapper = mountWith(AnnouncementForm, { batchName: 'b1' })
		await flushPromises()
		wrapper.vm.doc.subject = 'Hello'
		wrapper.vm.doc.announcement = '<p>Hi</p>'
		wrapper.vm.makeAnnouncement()
		await flushPromises()
		const send = sent(
			'lms.lms.batches.announcements.send_batch_announcement'
		)
		expect(send[0].method).toBe('POST')
		expect(body(send[0])).toEqual({
			batch: 'b1',
			subject: 'Hello',
			content: '<p>Hi</p>',
		})
		expect(close).toHaveBeenCalled()
	})
})
