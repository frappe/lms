import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

const { reloadUser, frappeRequest, getSidebarLinks, sidebarSettings } =
	vi.hoisted(() => ({
		reloadUser: vi.fn(),
		frappeRequest: vi.fn(),
		getSidebarLinks: vi.fn(),
		sidebarSettings: { data: undefined as unknown },
	}))

vi.mock('frappe-ui', () => {
	const resource = (options: Record<string, unknown>) => ({
		...options,
		reload: vi.fn(),
		reset: vi.fn(),
		data: null,
	})
	return {
		createResource: vi.fn(resource),
		createListResource: vi.fn(resource),
		frappeRequest,
	}
})
vi.mock('@/stores/user', () => ({
	usersStore: () => ({ userResource: { reload: reloadUser, reset: vi.fn() } }),
}))
vi.mock('@/stores/settings', () => ({
	useSettings: () => ({
		sidebarSettings,
		loadSidebarSettings: () => Promise.resolve(sidebarSettings.data),
	}),
}))
vi.mock('@/utils', () => ({ getSidebarLinks }))

import { sessionStore } from '@/stores/session'
import {
	loadUnreadCount,
	markAsRead,
	notifications,
	unreadCount,
	unreadNotifications,
} from '@/stores/notifications'
import {
	loadMobileNavLinks,
	otherLinks,
	sidebarLinks,
} from '@/stores/mobileNavLinks'
import {
	isLinkEnabled,
	overflowLinks,
	pickPrimaryTabs,
} from '@/utils/mobileNav'

const signIn = (cookie: string) => {
	Object.defineProperty(document, 'cookie', {
		value: cookie,
		configurable: true,
	})
	setActivePinia(createPinia())
	return sessionStore()
}
const count = unreadNotifications as unknown as {
	onSuccess: (data?: number) => void
	reload: ReturnType<typeof vi.fn>
}

beforeEach(() => vi.clearAllMocks())
afterEach(() => signIn(''))

describe('the session', () => {
	// A first visit has no user_id cookie, and get_user_info refuses guests.
	it.each([
		['', false],
		['user_id=Guest', false],
		['user_id=learner%40example.com', true],
	])(
		'with cookie %j is signed in: %s, and loads the user only then',
		(cookie, signedIn) => {
			expect(signIn(cookie).isLoggedIn).toBe(signedIn)
			expect(reloadUser).toHaveBeenCalledTimes(signedIn ? 1 : 0)
		}
	)
})

describe('the unread count', () => {
	it('publishes the count, reading an empty answer as none', () => {
		count.onSuccess(12)
		expect(unreadCount.value).toBe(12)
		count.onSuccess(undefined)
		expect(unreadCount.value).toBe(0)
	})

	it('is fetched and refreshed only for a signed-in user', () => {
		signIn('')
		loadUnreadCount()
		;(markAsRead as unknown as { onSuccess: () => void }).onSuccess()
		expect(count.reload).not.toHaveBeenCalled()
		expect((notifications as any).reload).toHaveBeenCalledOnce()

		signIn('user_id=learner%40example.com')
		loadUnreadCount()
		;(markAsRead as unknown as { onSuccess: () => void }).onSuccess()
		expect(count.reload).toHaveBeenCalledTimes(2)
	})
})

describe('the phone destinations', () => {
	const LEARNER = {
		isSignedIn: true,
		isModerator: false,
		isInstructor: false,
		isEvaluator: false,
	}
	const MODERATOR = { ...LEARNER, isModerator: true }
	const GUEST = { ...LEARNER, isSignedIn: false }
	const labels = (links: { value: { label: string }[] }) =>
		links.value.map((link) => link.label)

	beforeEach(() => {
		sidebarLinks.value = []
		otherLinks.value = []
		sidebarSettings.data = {}
		getSidebarLinks.mockReturnValue([
			{ items: [{ label: 'Home', icon: 'House', to: 'Home' }] },
			{
				items: [
					{ label: 'Courses', icon: 'BookOpen', to: 'Courses' },
					{ label: 'Batches', icon: 'Users', to: 'Batches' },
				],
			},
		])
		frappeRequest.mockResolvedValue({ enrolled: [], published: [] })
	})

	it('gives a moderator Programs and the extras, without asking', async () => {
		await loadMobileNavLinks(MODERATOR)
		await loadMobileNavLinks(MODERATOR)
		expect(labels(sidebarLinks)).toEqual([
			'Home',
			'Programs',
			'Courses',
			'Batches',
		])
		expect(labels(otherLinks)).toEqual([
			'Quizzes',
			'Assignments',
			'Programming Exercises',
			'Notifications',
			'Profile',
			'Log out',
		])
		expect(frappeRequest).not.toHaveBeenCalled()
	})

	it.each([
		[{ enrolled: [], published: [] }, false],
		[{ enrolled: [{ name: 'p1' }], published: [] }, true],
	])(
		'asks whether a learner reaches a program: %o gives Programs %s',
		async (programs, shown) => {
			frappeRequest.mockResolvedValue(programs)
			await loadMobileNavLinks(LEARNER)
			expect(frappeRequest).toHaveBeenCalledOnce()
			expect(labels(sidebarLinks).includes('Programs')).toBe(shown)
			expect(labels(otherLinks)).toEqual([
				'Notifications',
				'Profile',
				'Log out',
			])
		}
	)

	it('offers a guest nothing but Log in', async () => {
		await loadMobileNavLinks(GUEST)
		expect(labels(otherLinks)).toEqual(['Log in'])
		expect(frappeRequest).not.toHaveBeenCalled()
	})

	// The visibility filter runs last, so Programs spliced in after it cannot come back.
	it('drops what the admin switched off, Programs included', async () => {
		sidebarSettings.data = { batches: 0, programs: '0' }
		await loadMobileNavLinks(MODERATOR)
		expect(labels(sidebarLinks)).toEqual(['Home', 'Courses'])
	})

	it('hides nothing and adds nothing while the settings are unresolved', async () => {
		sidebarSettings.data = undefined
		await loadMobileNavLinks(MODERATOR)
		expect(labels(sidebarLinks)).toEqual(['Home', 'Courses', 'Batches'])
		expect(labels(otherLinks)).toEqual([])
	})
})

describe('the phone tab bar', () => {
	const link = (label: string) => ({ label, icon: 'Circle' })
	const signedIn = ['Home', 'Programs', 'Courses', 'Batches', 'Jobs'].map(link)
	const labels = (tabs: { label: string }[]) => tabs.map((tab) => tab.label)

	it('picks the primaries the admin left on, then You', () => {
		expect(labels(pickPrimaryTabs(signedIn, true))).toEqual([
			'Home',
			'Courses',
			'Batches',
			'Programs',
			'You',
		])
		expect(
			labels(
				pickPrimaryTabs(
					signedIn.filter((l) => l.label !== 'Batches'),
					true
				)
			)
		).toEqual(['Home', 'Courses', 'Programs', 'You'])
		expect(labels(pickPrimaryTabs([], true))).toEqual(['You'])
	})

	// The guest bar waits for no sidebar links; `[]` is guest access withdrawn, `{}` says nothing.
	it.each([
		[undefined, ['Courses', 'Batches', 'Jobs', 'Statistics', 'Log in']],
		[{}, ['Courses', 'Batches', 'Jobs', 'Statistics', 'Log in']],
		[{ batches: 0, jobs: '0' }, ['Courses', 'Statistics', 'Log in']],
		[[], ['Log in']],
	])('gives a guest with flags %j the tabs %j', (flags, tabs) => {
		expect(labels(pickPrimaryTabs([], false, flags as never))).toEqual(tabs)
	})

	it('reads a built-in sidebar row before the legacy key, and keeps Home on', () => {
		const row = (name1: string) => ({ name1, item_type: 'Built-in', hidden: 1 })
		expect(
			isLinkEnabled('Jobs', { sidebar_rows: [row('jobs')], jobs: 1 })
		).toBe(false)
		expect(
			isLinkEnabled('Jobs', {
				sidebar_rows: [{ name1: 'x', item_type: 'Web Page', hidden: 0 }],
				jobs: 0,
			})
		).toBe(false)
		expect(isLinkEnabled('Home', { sidebar_rows: [row('home')] })).toBe(true)
	})

	it('lists what did not fit on the bar once, in arrival order', () => {
		const overflow = overflowLinks(
			[...signedIn, link('Programs')],
			[link('Programs'), link('Log out')],
			['Home', 'Courses', 'You']
		)
		expect(labels(overflow)).toEqual(['Programs', 'Batches', 'Jobs', 'Log out'])
	})
})
