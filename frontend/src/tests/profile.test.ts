import { beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import dayjs from 'dayjs'
import { flushPromises, mount } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'
import { FrappeVue } from '@/data'
import type { FrappeConfig } from '@/data'
import type { MockRequest, Respond } from './helpers/frappe'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import Profile from '@/pages/Profile.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import ProfileAbout from '@/pages/ProfileAbout.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import ProfileEvaluationSchedule from '@/pages/ProfileEvaluationSchedule.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import ProfileEvaluator from '@/pages/ProfileEvaluator.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import ChangePasswordDialog from '@/components/Profile/ChangePasswordDialog.vue'

const { toast } = vi.hoisted(() => ({
	toast: { success: vi.fn(), error: vi.fn() },
}))
vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<typeof import('frappe-ui')>()),
	toast,
	usePageMeta: vi.fn(),
}))
vi.mock('vue-router', async (importOriginal) => ({
	...(await importOriginal<typeof import('vue-router')>()),
	useRoute: () =>
		reactive({ path: '/user/ada', name: 'ProfileAbout', query: {} }),
	useRouter: () => ({ push: vi.fn(), replace: vi.fn(), resolve: vi.fn() }),
}))
vi.mock('@/stores/session', () => ({
	sessionStore: () => ({ user: {}, brand: {}, branding: { data: {} } }),
}))

let requests: MockRequest[]
let plugins: [typeof FrappeVue, FrappeConfig][]
const serve = (respond: Respond) => {
	const installed = installFrappe(respond)
	requests = installed.requests
	plugins = [[FrappeVue, installed.frappe]]
}
const called = () =>
	requests.map((req) => `${req.method} ${methodOf(req).split('.').pop()}`)
const sent = (req: MockRequest) =>
	req.method === 'GET' ? Object.fromEntries(req.params) : JSON.parse(req.data)

beforeEach(() => vi.clearAllMocks())

describe('Profile', () => {
	const moderator = (username = 'mod') =>
		reactive({
			data: { username, can_manage_members: true },
			isLoading: false,
			mutate: vi.fn().mockResolvedValue({}),
		})
	const mountProfile = ($user: object) =>
		mount(Profile, {
			props: { username: 'ada' },
			global: {
				plugins,
				provide: { $user },
				stubs: {
					RouterView: {
						props: ['profile'],
						template: '<p data-testid="tab">{{ profile.data.name }}</p>',
					},
					PageHeader: { template: '<div><slot name="actions" /></div>' },
					HeaderButton: { template: '<button data-testid="refresh" />' },
					ProfileCover: true,
					ProfileAvatar: true,
					ProfileSocialLinks: true,
					ChangePasswordDialog: true,
					TabButtons: true,
				},
			},
		})

	it('gives a moderator the profile with the email it reads from User', async () => {
		serve((req) =>
			message(
				methodOf(req).endsWith('get_value')
					? { name: 'ada@x.com' }
					: { username: 'ada', full_name: 'Ada' }
			)
		)
		const wrapper = mountProfile(moderator())
		await flushPromises()
		expect(called()).toEqual(['GET get_profile_details', 'POST get_value'])
		expect(sent(requests[0])).toEqual({ username: 'ada' })
		expect(wrapper.find('[data-testid="tab"]').text()).toBe('ada@x.com')
	})

	it('refreshes the session, then the user and the profile', async () => {
		serve(() =>
			message({ username: 'ada', name: 'ada@x.com', full_name: 'Ada' })
		)
		const $user = moderator('ada')
		const wrapper = mountProfile($user)
		await flushPromises()
		await wrapper.find('[data-testid="refresh"]').trigger('click')
		await flushPromises()
		expect(called()).toEqual([
			'GET get_profile_details',
			'POST clear',
			'GET get_profile_details',
		])
		expect($user.mutate).toHaveBeenCalled()
		expect(toast.success).toHaveBeenCalledWith('Session refreshed successfully')
	})

	it('asks nothing for a guest', async () => {
		serve(() => message({}))
		mountProfile(reactive({ data: null, isLoading: false, mutate: vi.fn() }))
		await flushPromises()
		expect(requests).toHaveLength(0)
	})
})

describe('ProfileAbout', () => {
	it('shows each badge once with how many times it was earned', async () => {
		serve(() =>
			message([
				{ badge: 'Star', badge_image: '/a.png' },
				{ badge: 'Star', badge_image: '/a.png' },
				{ badge: 'Owl', badge_image: '/b.png' },
			])
		)
		const wrapper = mount(ProfileAbout, {
			props: { profile: { data: { username: 'ada' } } },
			global: {
				plugins,
				provide: { $user: { data: {} }, $dayjs: dayjs },
				stubs: {
					HoverCard: { template: '<div><slot name="trigger" /></div>' },
				},
			},
		})
		await flushPromises()
		expect(called()).toEqual(['GET get_badges'])
		expect(sent(requests[0])).toEqual({ username: 'ada' })
		expect(wrapper.findAll('img')).toHaveLength(2)
		expect(wrapper.text()).toContain('2')
	})
})

describe('ProfileEvaluationSchedule', () => {
	it("lists the evaluator's evaluations that are not cancelled", async () => {
		serve(() => ({ data: { data: [] } }))
		const wrapper = mount(ProfileEvaluationSchedule, {
			props: { profile: { data: { name: 'ev@x.com' } } },
			global: {
				plugins,
				provide: { $user: { data: {} }, $dayjs: dayjs },
				stubs: { Calendar: true },
			},
		})
		await flushPromises()
		expect(requests[0].method).toBe('GET')
		expect(requests[0].url).toContain('/api/resource/LMS Certificate Request')
		const params = requests[0].params
		expect(JSON.parse(params.filters)).toEqual({
			evaluator: 'ev@x.com',
			status: ['!=', 'Cancelled'],
		})
		expect(params.limit).toBe(500)
		expect(wrapper.find('[data-testid="empty-schedule"]').exists()).toBe(true)
	})
})

describe('ProfileEvaluator', () => {
	it('saves the week through a POST and shows what the server kept', async () => {
		const details = (from: string) => ({
			timezone: 'Asia/Kolkata',
			slots: {
				schedule: [{ day: 'Monday', start_time: from, end_time: '12:00:00' }],
			},
			calendar: {},
		})
		serve((req) =>
			message(
				methodOf(req).endsWith('save_evaluator_availability')
					? details('10:00:00')
					: details('09:00:00')
			)
		)
		const wrapper = mount(ProfileEvaluator, {
			props: { profile: { data: { name: 'ev@x.com', username: 'ev' } } },
			global: {
				plugins,
				provide: { $user: { data: { username: 'ev' } } },
				stubs: {
					ProfileEvaluatorHours: true,
					ProfileEvaluatorCalendar: true,
					DateRangePicker: true,
				},
			},
		})
		await flushPromises()
		const hours = wrapper.findComponent({ name: 'ProfileEvaluatorHours' })
		expect(hours.props('week').Monday).toHaveLength(1)
		hours.vm.$emit('update:week', { ...hours.props('week'), Monday: [] })
		await flushPromises()
		const save = wrapper
			.findAll('button')
			.find((button) => button.text() === 'Save')!
		await save.trigger('click')
		await flushPromises()
		expect(called()).toEqual([
			'GET get_evaluator_details',
			'POST save_evaluator_availability',
		])
		expect(sent(requests[0])).toEqual({ evaluator: 'ev@x.com' })
		expect(hours.props('week').Monday[0]).toMatchObject({ start: '10:00' })
		expect(toast.success).toHaveBeenCalledWith('Availability saved')
	})
})

describe('ChangePasswordDialog', () => {
	it('updates the password through a POST', async () => {
		serve(() => message(null))
		const wrapper = mount(ChangePasswordDialog, {
			props: { open: true },
			global: {
				plugins,
				provide: { $user: { data: { name: 'ada@x.com' } } },
				stubs: { Dialog: { template: '<div><slot /></div>' } },
			},
		})
		const inputs = wrapper.findAll('input')
		await inputs[0].setValue('old')
		await inputs[1].setValue('new')
		await inputs[2].setValue('new')
		await wrapper.find('form').trigger('submit')
		await flushPromises()
		expect(called()).toEqual(['POST update_password'])
		expect(sent(requests[0])).toEqual({
			old_password: 'old',
			new_password: 'new',
		})
		expect(toast.success).toHaveBeenCalled()
	})
})
