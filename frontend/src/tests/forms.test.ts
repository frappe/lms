import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, reactive, ref } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { withSetup } from './helpers/withSetup'

const { submitResource, toast, server } = vi.hoisted(() => ({
	submitResource: vi.fn(),
	toast: { success: vi.fn(), warning: vi.fn(), error: vi.fn() },
	server: { loaded: true },
}))

const COURSE = {
	name: 'c1',
	title: 'Python',
	category: 'Code',
	short_introduction: 'Learn',
	description: '<p>All of it</p>',
	...Object.fromEntries(
		[
			'published',
			'upcoming',
			'disable_self_learning',
			'enforce_lesson_completion',
			'paid_course',
			'featured',
			'enable_certification',
			'paid_certificate',
			'evaluation',
		].map((flag) => [flag, 0])
	),
	chapters: [{ chapter: 'ch-1' }],
	people: [{ member: 'ada', role: 'Editor' }],
	modified: '2026-12-08 20:00:00',
}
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

vi.mock('frappe-ui', () => ({
	createDocumentResource: ({ doctype }: { doctype: string }) => {
		const record = () =>
			structuredClone(doctype === 'LMS Course' ? COURSE : BATCH)
		return reactive({
			doc: record(),
			originalDoc: server.loaded ? record() : null,
			reload: vi.fn(),
			setValue: { loading: false },
		})
	},
	toast,
}))
vi.mock('@/utils', () => ({
	getMetaInfo: () => Promise.resolve(),
	updateMetaInfo: vi.fn(),
}))
vi.mock('@/utils/resource', () => ({
	submitResource,
	reportAutosaveError: vi.fn(),
}))

import { changedFields } from '@/utils/formSave'
import {
	courseFieldsToSave,
	missingCourseFields,
	takeFromServer,
} from '@/utils/courseForm'
import { missingBatchFields } from '@/utils/batchForm'
import { useBatchForm } from '@/pages/Batches/composables/useBatchForm'
import { useCourseForm } from '@/composables/useCourseForm'
import { NEW_RECORD, useSettingsSource } from '@/composables/useSettingsSource'

const sent = () => submitResource.mock.calls[0][1]

beforeEach(() => {
	submitResource.mockReset()
	server.loaded = true
})

describe('what a form sends', () => {
	const original = {
		title: 'Spring',
		description: 'Old',
		published: 0,
		end_date: undefined,
	}

	it.each([
		['an edit', { description: 'New' }, { description: 'New' }],
		['a cleared field', { description: '' }, { description: '' }],
		['a switch written as 1/0 over a boolean', { published: false }, {}],
		['null over a missing value', { end_date: null }, {}],
	])('counts %s', (_, edit, expected) => {
		expect(changedFields({ ...original, ...edit }, original)).toEqual(expected)
	})

	it('never sends a field it does not own', () => {
		expect(
			changedFields({ courses: [] }, { courses: [1] }, ['courses'])
		).toEqual({})
	})

	it('never sends the course outline or the derived instructors', () => {
		// A form loaded before a plan was drafted held no chapters and saved them away.
		const fields = courseFieldsToSave(
			{ ...COURSE, chapters: [], instructors: [], evaluator: 'x' },
			null
		)
		expect(Object.keys(fields)).not.toContain('chapters')
		expect(Object.keys(fields)).not.toContain('instructors')
		expect(Object.keys(fields)).not.toContain('modified')
	})

	it('takes what another tab saved without counting it as a change', () => {
		const resource = {
			doc: { ...COURSE, paid_course: 1 },
			originalDoc: { ...COURSE },
		}
		takeFromServer(resource, { title: 'Python 2' })
		expect(resource.doc.title).toBe('Python 2')
		expect(courseFieldsToSave(resource.doc, resource.originalDoc)).toEqual({
			paid_course: 1,
		})
		expect(() => takeFromServer(null, { title: 'x' })).not.toThrow()
	})
})

describe('required fields', () => {
	it.each([
		[{ paid_course: 1, currency: 'INR', course_price: 0 }, ['price']],
		[{ paid_certificate: 1, currency: null, course_price: 10 }, ['price']],
		[{ paid_course: 0, course_price: 0 }, []],
		[{ title: '<p> </p>' }, ['title']],
	])('course %o misses %o', (edit, missing) => {
		const fields = missingCourseFields({
			doc: { ...COURSE, ...edit } as never,
			instructors: ['ada'],
		})
		expect(fields.map((field) => field.key)).toEqual(missing)
	})

	it('needs a price only on a paid batch', () => {
		const missing = (edit: object) =>
			missingBatchFields({
				doc: { ...BATCH, ...edit } as never,
				instructors: ['ada'],
			}).map((field) => field.key)
		expect(missing({})).toEqual([])
		expect(missing({ paid_batch: 1, amount: 0 })).toEqual([
			'currency',
			'amount',
		])
		expect(missing({ start_time: null })).toEqual(['times'])
	})
})

describe('the batch form', () => {
	const open = async () => {
		const batch = { data: {}, reload: vi.fn() }
		const form = withSetup(() =>
			useBatchForm(
				() => 'b1',
				batch as never,
				() => true
			)
		)
		await flushPromises()
		return form
	}

	it('is clean on load, dirty on an edit and clean once it is put back', async () => {
		const form = await open()
		expect(form.isDirty.value).toBe(false)
		form.doc.value!.title = 'Cohort 2'
		await nextTick()
		expect(form.isDirty.value).toBe(true)
		form.doc.value!.title = 'Cohort 1'
		await nextTick()
		expect(form.isDirty.value).toBe(false)
	})

	it('saves only the changed fields, never a time it only padded', async () => {
		// The server sends 9:30:00 and the form holds 09:30.
		const form = await open()
		expect(form.doc.value!.start_time).toBe('09:30')
		form.doc.value!.title = 'Cohort 2'
		form.instructors.value = ['ada', 'cora']
		await form.submit()
		expect(sent()).toEqual({
			title: 'Cohort 2',
			people: [
				{ member: 'ada', role: 'Editor' },
				{ member: 'cora', role: 'Editor' },
			],
		})
	})

	it('does not save the cached copy before the server has answered', async () => {
		server.loaded = false
		const form = await open()
		form.doc.value!.title = 'Cohort 2'
		expect(await form.submit()).toBe(false)
		expect(submitResource).not.toHaveBeenCalled()
		expect(toast.warning).toHaveBeenCalled()
	})
})

describe('the course form', () => {
	const open = async () => {
		const course = { data: null, reload: vi.fn() }
		const form = withSetup(() =>
			useCourseForm('c1', course as never, () => true)
		)
		form.resource.doc = structuredClone(COURSE) as never
		await flushPromises()
		return form
	}

	it('is dirty only after an edit, and not for a switch the server answered', async () => {
		const form = await open()
		expect(form.isDirty.value).toBe(false)
		form.markDirty()
		form.resource.doc!.published = 0 as never
		await nextTick()
		expect(form.isDirty.value).toBe(false)
		form.resource.doc!.published = 1 as never
		await nextTick()
		expect(form.isDirty.value).toBe(true)
	})

	it('saves the changed fields against the server copy', async () => {
		const form = await open()
		form.markDirty()
		form.resource.doc!.title = 'Python 3'
		await form.submit()
		expect(sent()).toEqual({ title: 'Python 3', related_courses: [] })
	})
})

describe('a settings draft', () => {
	const draftOn = (defaults?: () => Record<string, unknown>) =>
		useSettingsSource(
			{ doctype: 'LMS Badge', record: 'route' },
			{ record: ref(NEW_RECORD), defaults }
		)

	it('is clean on its defaults and dirty once one changes', () => {
		const source = draftOn(() => ({ event: 'New' }))
		expect(source.doc).toMatchObject({ event: 'New' })
		expect(source.isDirty).toBe(false)
		source.doc!.event = 'Manual Assignment'
		expect(source.isDirty).toBe(true)
	})

	it('is dirty once it holds anything, with no defaults', () => {
		const source = draftOn()
		expect(source.isDirty).toBe(false)
		source.doc!.title = 'Course Champion'
		expect(source.isDirty).toBe(true)
	})
})
