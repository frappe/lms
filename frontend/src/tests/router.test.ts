import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { createMemoryHistory, createRouter, routerKey } from 'vue-router'
import { withSetup } from './helpers/withSetup'

const { session, user, settings, getSetupState, redirectToLogin } = vi.hoisted(
	() => ({
		session: { isLoggedIn: true },
		user: {
			data: {} as Record<string, unknown>,
			whenLoaded: () => Promise.resolve(),
		},
		settings: {
			data: { allow_guest_access: 1 },
			whenLoaded: () => Promise.resolve(),
		},
		getSetupState: vi.fn(),
		redirectToLogin: vi.fn(),
	})
)
vi.mock('@/data', () => ({
	useFrappe: () => ({ call: { get: getSetupState } }),
}))
vi.mock('@/stores/user', () => ({ usersStore: () => ({ userResource: user }) }))
vi.mock('@/stores/session', () => ({ sessionStore: () => session }))
vi.mock('@/stores/settings', () => ({ useSettings: () => ({ settings }) }))
vi.mock('@/utils/login', () => ({ redirectToLogin }))

import { routes } from '@/routes'
import { openFormRoute, useFormRoute } from '@/composables/useFormRoute'

// The real table, with its pages left unloaded.
const stubbed = (table: typeof routes): typeof routes =>
	table.map((record: any) => ({
		...record,
		...(record.component && { component: { render: () => null } }),
		...(record.children && { children: stubbed(record.children) }),
	}))
const makeRouter = () =>
	createRouter({ history: createMemoryHistory(), routes: stubbed(routes) })

const route = (name: string, meta: Record<string, unknown> = {}) => ({
	name,
	path: `/${name}`,
	fullPath: `/${name}`,
	meta,
})

// A fresh module per test: the setup check runs once per app load.
async function navigate(to = route('Courses'), from = route('')) {
	vi.resetModules()
	const { guardNavigation } = await import('@/router')
	const next = vi.fn()
	await guardNavigation(to, { ...from, name: from.name || undefined }, next)
	return next
}

beforeEach(() => {
	session.isLoggedIn = true
	user.data = {}
	user.whenLoaded = () => Promise.resolve()
	settings.data = { allow_guest_access: 1 }
	getSetupState
		.mockReset()
		.mockResolvedValue({ message: { needs_setup: false } })
	redirectToLogin.mockReset()
})

describe('the navigation guard', () => {
	it('lets a signed-in user through', async () => {
		expect(await navigate()).toHaveBeenCalledWith()
	})

	it('sends a guest to log in for a page that needs it', async () => {
		session.isLoggedIn = false
		const next = await navigate(route('Notifications', { requiresLogin: true }))
		expect(redirectToLogin).toHaveBeenCalled()
		expect(next).toHaveBeenCalledWith(false)
	})

	it.each([
		[1, true],
		[0, false],
	])(
		'lets a guest browse when guest access is %i',
		async (allowed, through) => {
			session.isLoggedIn = false
			settings.data = { allow_guest_access: allowed }
			const next = await navigate()
			expect(next).toHaveBeenCalledWith(...(through ? [] : [false]))
			expect(redirectToLogin).toHaveBeenCalledTimes(through ? 0 : 1)
		}
	)

	it('treats a failed user load as a guest', async () => {
		user.whenLoaded = () => Promise.reject(new Error('403'))
		settings.data = { allow_guest_access: 0 }
		expect(await navigate()).toHaveBeenCalledWith(false)
	})

	it('keeps everyone but a System Manager off Setup', async () => {
		expect(await navigate(route('Setup'))).toHaveBeenCalledWith({
			name: 'Home',
		})
		user.data = { can_manage_settings: true }
		expect(await navigate(route('Setup'))).toHaveBeenCalledWith()
	})

	it.each([
		[{ needs_setup: true }, false, { name: 'Setup' }],
		[{ needs_setup: true, needs_password: false }, true, undefined],
		[{ needs_setup: true, needs_password: true }, true, { name: 'Setup' }],
		[{ needs_setup: false }, false, undefined],
	])(
		'sends a System Manager of a site in state %o (developer mode %s) to %o',
		async (state, developerMode, target) => {
			user.data = { can_manage_settings: true, developer_mode: developerMode }
			getSetupState.mockResolvedValue({ message: state })
			const next = await navigate()
			expect(next).toHaveBeenCalledWith(...(target ? [target] : []))
		}
	)

	it('fails open when the setup check fails', async () => {
		user.data = { can_manage_settings: true }
		getSetupState.mockRejectedValue(new Error('down'))
		expect(await navigate()).toHaveBeenCalledWith()
	})

	it('skips the checks for a hash or query change on the same page', async () => {
		session.isLoggedIn = false
		settings.data = { allow_guest_access: 0 }
		const page = route('Courses')
		expect(await navigate(page, page)).toHaveBeenCalledWith()
	})
})

describe('the route table', () => {
	const resolve = async (path: string) => {
		const router = makeRouter()
		await router.push(path)
		return router.currentRoute.value
	}

	// A fixed segment outranks a docname, so `new` cannot be read as a record.
	it.each([
		['/courses/new', 'NewCourse'],
		['/courses/import', 'CourseImport'],
		['/batches/new', 'NewBatch'],
		['/assignments/edit/new', 'AssignmentForm'],
		['/assignments/submissions', 'AssignmentSubmissions'],
		['/courses/intro', 'CourseDetail'],
	])('resolves %s to %s', async (path, name) => {
		expect((await resolve(path)).name).toBe(name)
	})

	it.each([
		['/assignments/ASG-1?tab=details', 'AssignmentForm', { tab: 'details' }],
		[
			'/assignment-submissions?assignmentID=ASG-1',
			'AssignmentSubmissions',
			{ assignment: 'ASG-1' },
		],
		[
			'/programming-exercises/E1/submission/S1?x=1',
			'ProgrammingExerciseSubmission',
			{ x: '1' },
		],
	])('redirects the retired %s', async (path, name, query) => {
		const current = await resolve(path)
		expect(current.name).toBe(name)
		expect(current.query).toEqual(query)
	})

	it.each([
		[1440, '/#settings/members/a@b.c'],
		[390, '/settings/users/a@b.c'],
	])('at %ipx opens a member at %s', async (width, fullPath) => {
		vi.stubGlobal('innerWidth', width)
		expect((await resolve('/settings/users/a@b.c')).fullPath).toBe(fullPath)
		vi.unstubAllGlobals()
	})
})

describe('a form route', () => {
	const at = async (path: string) => {
		const router = makeRouter()
		await router.push(path)
		return router
	}

	it('closes back to the page it was opened over, once for two presses', async () => {
		const router = await at('/batches/B1#classes')
		await openFormRoute(router, '/batches/B1/live-class/new#classes')
		const back = vi.spyOn(router, 'back')
		const form = withSetup(() => useFormRoute({ name: 'Batches' }), {
			[routerKey]: router,
		})
		expect(form.openedByUs).toBe(true)
		form.close()
		form.close()
		expect(back).toHaveBeenCalledOnce()
	})

	it('replaces to its parent when deep-linked', async () => {
		const router = await at('/batches/B1/live-class/new')
		const replace = vi.spyOn(router, 'replace')
		const form = withSetup(() => useFormRoute('/batches/B1'), {
			[routerKey]: router,
		})
		form.close()
		await flushPromises()
		expect(replace).toHaveBeenCalledWith('/batches/B1')
	})
})
