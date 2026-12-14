import { afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, inject, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import {
	asStudent,
	provideStudentView,
	useStudentView,
} from '@/composables/useStudentView'
import { summarisePeople } from '@/utils/peopleSummary'
import { isInstructorOf } from '@/utils/instructors'
import { withoutSelectedRows } from '@/utils/programSelection'
import { assignmentSubmissionFromLink } from '@/utils/notificationLinks'
import { openExternal } from '@/utils/openExternal'

const MODERATOR = {
	name: 'mod@example.com',
	full_name: 'Mod Erator',
	is_moderator: true,
	is_instructor: true,
	is_evaluator: true,
	is_system_manager: true,
	is_student: false,
	roles: ['Moderator', 'LMS Instructor', 'LMS Evaluator', 'LMS Student'],
}

// A moderator in Student View was offered the Grade select on their own submission.
describe('Student View', () => {
	it('turns every staff flag and role off, keeping who the user is', () => {
		expect(asStudent(MODERATOR)).toEqual({
			...MODERATOR,
			is_moderator: false,
			is_instructor: false,
			is_evaluator: false,
			is_system_manager: false,
			is_student: true,
			roles: ['LMS Student'],
		})
		expect(asStudent(null)).toBe(null)
	})

	it('shadows $user for the page below while on, and restores it when off', async () => {
		const active = ref(true)
		let seen!: () => [boolean, boolean, string]
		const Probe = defineComponent({
			setup() {
				const user = inject<{ data: typeof MODERATOR }>('$user')!
				const isStudentView = useStudentView()
				seen = () => [
					user.data.is_moderator,
					isStudentView.value,
					user.data.name,
				]
				return () => null
			},
		})
		mount(
			defineComponent({
				setup() {
					provideStudentView({ data: { ...MODERATOR } }, () => active.value)
					return () => h(Probe)
				},
			})
		)
		expect(seen()).toEqual([false, true, MODERATOR.name])
		active.value = false
		await nextTick()
		expect(seen()).toEqual([true, false, MODERATOR.name])
	})
})

describe('people', () => {
	it.each([
		[[], ''],
		[['ashley@example.com'], 'ashley'],
		[['Dharmesh Shah', 'Ashley Ippolito'], 'Dharmesh and Ashley'],
		[
			['Dharmesh Shah', 'Ashley Ippolito', 'Sayali Yewale'],
			'Dharmesh, Ashley and Sayali',
		],
		[
			['Dharmesh Shah', 'Ashley Ippolito', 'Sayali Yewale', 'Jannat Patel'],
			'Dharmesh, Ashley and others',
		],
	])('summarises %o as %j', (names, summary) => {
		expect(summarisePeople(names)).toBe(summary)
	})

	// Another user's profile carries no name (an email), only a username.
	it('matches an instructor on username, never on a missing one', () => {
		expect(isInstructorOf([{ username: 'ivy' }], 'ivy')).toBe(true)
		expect(isInstructorOf([{ username: '' }], '')).toBe(false)
		expect(isInstructorOf(null, 'ivy')).toBe(false)
	})

	it('removes a selected program row by its key or by its row name', () => {
		const rows = [
			{ name: 'row-1', course: 'course-a' },
			{ name: 'row-2', course: 'course-b' },
		]
		expect(withoutSelectedRows(rows, ['course-a'], ['name', 'course'])).toEqual(
			[rows[1]]
		)
		expect(withoutSelectedRows(rows, ['row-2'], ['name', 'course'])).toEqual([
			rows[0],
		])
	})
})

describe('links', () => {
	afterEach(() => vi.restoreAllMocks())

	it.each([
		[
			'/lms/assignment-submission/ASG-1/SUB-1',
			{ assignmentID: 'ASG-1', submissionName: 'SUB-1' },
		],
		[
			'/learn/assignment-submission/ASG-1/SUB-1',
			{ assignmentID: 'ASG-1', submissionName: 'SUB-1' },
		],
		['/lms/courses/COURSE-1', null],
	])('reads the notification link %s', (link, route) => {
		expect(assignmentSubmissionFromLink(link)).toEqual(route)
	})

	it('opens an external URL without an opener, and never an unsafe one', () => {
		const open = vi.spyOn(window, 'open').mockReturnValue(null)
		openExternal('javascript:alert(1)')
		openExternal('/\\evil.test')
		expect(open).not.toHaveBeenCalled()
		openExternal('https://x.test/a')
		expect(open).toHaveBeenCalledWith('https://x.test/a', '_blank', 'noopener')
	})
})

describe('translations', () => {
	afterEach(() => {
		vi.resetModules()
		delete (window as any).translatedMessages
		delete (window as any).lmsTranslations
	})

	it('fills values both the Desk way and the LMS way', async () => {
		;(window as any).translatedMessages = { 'Row {0}': 'Zeile {0}' }
		await import('@/translation.js')
		const translate = (window as any).__
		expect(translate('Row {0}', [7])).toBe('Zeile 7')
		expect(translate('Row {0}').format(7)).toBe('Zeile 7')
	})

	// main.js waits for messages before mounting; a hung request must not leave the page blank.
	it('lets the app mount when the request hangs, and applies late messages', async () => {
		vi.useFakeTimers()
		let arrive: (messages: Record<string, string>) => void = () => {}
		;(window as any).lmsTranslations = new Promise(
			(resolve) => (arrive = resolve)
		)
		const { loadTranslations } = await import('@/translation.js')
		const loaded = loadTranslations()
		await vi.advanceTimersByTimeAsync(3000)
		await loaded
		expect((window as any).__('Courses')).toBe('Courses')
		arrive({ Courses: 'الدورات' })
		await vi.runAllTimersAsync()
		expect((window as any).__('Courses')).toBe('الدورات')
	})
})
