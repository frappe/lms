import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const { search, router, user, settings, sidebarLinks } = vi.hoisted(() => ({
	/** The search endpoint, handed the query params of each request. */
	search: vi.fn(),
	router: {
		currentRoute: {
			value: { hash: '', query: {}, fullPath: '/courses', matched: [{}] },
		},
		options: { history: { state: {} } },
		push: vi.fn(),
		replace: vi.fn(),
	},
	user: { data: {} as Record<string, unknown> },
	settings: {
		isSettingsOpen: false,
		isSettingsMounted: true,
		sidebarSettings: { data: null as unknown },
		loadSidebarSettings: async () => null,
	},
	sidebarLinks: { value: [] as { items: { to: string }[] }[] },
}))

// An undebounced search, so each typed query reaches the server at once.
vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<typeof import('frappe-ui')>()),
	debounce: (fn: () => void) => Object.assign(fn, { cancel: () => {} }),
}))
vi.mock('vue-router', () => ({ useRouter: () => router }))
vi.mock('@/stores/user', () => ({ usersStore: () => ({ userResource: user }) }))
vi.mock('@/stores/settings', () => ({ useSettings: () => settings }))
vi.mock('@/utils', () => ({ getSidebarLinks: () => sidebarLinks.value }))

import {
	visibleCategories,
	visibleNavTargets,
} from '@/components/CommandPalette/categories'
import { routeForSearchHit } from '@/components/CommandPalette/paletteTypes'
import { canEditPrograms } from '@/utils/recordRoutes'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'
import {
	clickItem,
	flush,
	keydown,
	mountPalette,
	paletteInput,
	paletteItemValues,
	paletteText,
	type,
	unmountPalette,
} from './helpers/commandPalette'

const links = (...routes: string[]) => [{ items: routes.map((to) => ({ to })) }]
const ADMIN = links(
	'Courses',
	'Batches',
	'Programs',
	'Jobs',
	'Quizzes',
	'Statistics'
)
const COURSE = { doctype: 'LMS Course', name: 'kube', title: 'Kubernetes' }

const titles = () => paletteItemValues().map((item) => item.title)
const answer = (data: unknown) => search.mockResolvedValue(data)
let requests: MockRequest[]

const paramsOf = (req: MockRequest) => {
	const params: Record<string, string> = {}
	req.params?.forEach((value: string, key: string) => (params[key] = value))
	return params
}

beforeEach(() => {
	sidebarLinks.value = ADMIN
	user.data = { can_manage_learning: true }
	settings.isSettingsMounted = true
	settings.sidebarSettings.data = null
	search.mockReset().mockResolvedValue([])
	;({ requests } = installFrappe(async (req) =>
		message(await search(paramsOf(req)))
	))
	router.push.mockClear()
})
afterEach(unmountPalette)

describe('the palette categories', () => {
	const ids = (sidebar: ReturnType<typeof links>, flags?: object) => [
		...visibleCategories(sidebar, flags as never).map((c) => c.label),
		...visibleNavTargets(sidebar, flags as never).map((t) => t.label),
	]

	// The palette offers what the sidebar offers, so a guest sees no Programs.
	it.each([
		[
			'a guest',
			links('Courses', 'Statistics'),
			undefined,
			['Courses', 'Statistics'],
		],
		[
			'an admin',
			ADMIN,
			undefined,
			['Courses', 'Batches', 'Programs', 'Jobs', 'Quizzes', 'Statistics'],
		],
		[
			'a site with Jobs off',
			ADMIN,
			{ jobs: 0, statistics: '0' },
			['Courses', 'Batches', 'Programs', 'Quizzes'],
		],
		[
			'a site with a two-word target off',
			links('ProgrammingExercises'),
			{ programming_exercises: 0 },
			[],
		],
		[
			'a sidebar of URLs',
			links('https://example.com', 'help@example.com'),
			undefined,
			[],
		],
	])('for %s are %o', (_, sidebar, flags, expected) => {
		expect(ids(sidebar, flags)).toEqual(expected)
	})

	it.each([
		['LMS Course', {}, 'CourseDetail', { courseName: 'x' }],
		['LMS Batch', {}, 'BatchDetail', { batchName: 'x' }],
		['Job Opportunity', {}, 'JobDetail', { job: 'x' }],
		['LMS Assignment', {}, 'AssignmentForm', { assignmentID: 'x' }],
		[
			'LMS Program',
			{ canEditPrograms: true },
			'ProgramForm',
			{ programName: 'x' },
		],
		[
			'LMS Program',
			{ canEditPrograms: false },
			'ProgramDetail',
			{ programName: 'x' },
		],
	])('opens a %s hit (%o) at %s', (doctype, context, name, params) => {
		expect(routeForSearchHit(doctype, 'x', context)).toMatchObject({
			name,
			params,
		})
	})

	it('drops a hit with no route', () => {
		expect(routeForSearchHit('ToDo', 'x')).toBeNull()
	})

	it.each([
		[{ can_create_program: true }, false, true],
		[{ can_create_program: false }, false, false],
		[{ can_create_program: true }, true, false],
	])('lets %o edit programs (read-only site %s): %s', (data, readOnly, may) => {
		;(window as any).read_only_mode = readOnly
		expect(canEditPrograms(data as never)).toBe(may)
		;(window as any).read_only_mode = false
	})
})

describe('the palette', () => {
	it('scopes a search to an opened category and leaves it on Backspace', async () => {
		await mountPalette()
		await clickItem((item) => item.title === 'Batches')
		await type('autumn')
		expect(requests.at(-1)?.method).toBe('GET')
		expect(methodOf(requests.at(-1)!)).toBe('lms.command_palette.search_sqlite')
		expect(search).toHaveBeenLastCalledWith({
			query: 'autumn',
			category: 'batches',
		})
		await type('')
		await keydown(paletteInput(), 'Backspace')
		expect(titles()).toContain('Courses')
	})

	it('forgets the category once it closes', async () => {
		const wrapper = await mountPalette()
		await clickItem((item) => item.title === 'Courses')
		await wrapper.setProps({ modelValue: false })
		await wrapper.setProps({ modelValue: true })
		await flush()
		expect(titles()).toContain('Batches')
	})

	it('offers Settings only to a moderator with the dialog mounted', async () => {
		await mountPalette()
		expect(titles()).toContain('Settings')
		user.data = { can_manage_learning: false }
		await mountPalette()
		expect(titles()).not.toContain('Settings')
		user.data = { can_manage_learning: true }
		settings.isSettingsMounted = false
		await mountPalette()
		expect(titles()).not.toContain('Settings')
	})

	it('ignores a response a newer request overtook', async () => {
		let releaseFirst: (value: unknown) => void = () => {}
		search.mockImplementation(async ({ query }) =>
			query === 'kub'
				? new Promise((resolve) => (releaseFirst = resolve))
				: [{ title: 'Courses', items: [COURSE] }]
		)
		await mountPalette()
		await type('kub')
		await type('kube')
		releaseFirst([{ title: 'Courses', items: [{ ...COURSE, title: 'Stale' }] }])
		await flush()
		expect(titles()).toContain('Kubernetes')
		expect(titles()).not.toContain('Stale')
	})

	it('drops the root search once a category is opened', async () => {
		const releases: ((value: unknown) => void)[] = []
		search.mockImplementation(
			() => new Promise((resolve) => releases.push(resolve))
		)
		await mountPalette()
		await type('batc')
		const root = releases.splice(0)
		await type('')
		await clickItem((item) => item.title === 'Batches')
		root.forEach((release) => release([{ title: 'Courses', items: [COURSE] }]))
		await flush()
		expect(titles()).not.toContain('Kubernetes')
	})

	it('reports a failed search even when a section matched the query', async () => {
		search.mockRejectedValue(new Error('500'))
		await mountPalette()
		await type('cour')
		expect(titles()).toContain('Courses')
		expect(paletteText()).toContain('Could not search')
	})

	it('shows stale rows but does not open them', async () => {
		answer([{ title: 'Courses', items: [COURSE] }])
		await mountPalette()
		await type('kube')
		search.mockReturnValue(new Promise(() => {}))
		await type('docker')
		await clickItem((item) => item.title === 'Kubernetes')
		expect(router.push).not.toHaveBeenCalled()
	})

	it('opens an assignment as a form route over the page it left', async () => {
		answer([
			{
				title: 'Results',
				items: [{ doctype: 'LMS Assignment', name: 'A1', title: 'Essay' }],
			},
		])
		await mountPalette()
		await type('essay')
		await clickItem((item) => item.title === 'Essay')
		expect(router.push).toHaveBeenCalledWith(
			expect.objectContaining({
				name: 'AssignmentForm',
				state: { lmsFormEntry: true, lmsFormBackground: '/courses' },
			})
		)
	})
})
