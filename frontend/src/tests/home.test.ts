import { beforeEach, describe, expect, it, vi } from 'vitest'
import dayjs from 'dayjs'
import { flushPromises, mount } from '@vue/test-utils'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import Home from '@/pages/Home/Home.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import AdminHome from '@/pages/Home/AdminHome.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import StudentHome from '@/pages/Home/StudentHome.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import LearnerWelcome from '@/pages/Home/LearnerWelcome.vue'

vi.mock('frappe-ui', async (importOriginal) => ({
	...(await importOriginal<typeof import('frappe-ui')>()),
	usePageMeta: vi.fn(),
}))
const { capture } = vi.hoisted(() => ({ capture: vi.fn() }))
vi.mock('@framework/ui/telemetry/index', () => ({
	useTelemetry: () => ({ capture }),
}))
vi.mock('@/stores/session', () => ({ sessionStore: () => ({ brand: {} }) }))

const reads = (requests: MockRequest[]) =>
	requests.map((req) => `${req.method} ${methodOf(req).split('.').pop()}`)

const mountHome = (user: Record<string, boolean>) =>
	mount(Home, {
		global: {
			provide: { $user: { data: user } },
			stubs: { AdminHome: true, StudentHome: true, Streak: true },
		},
	})

beforeEach(() => capture.mockClear())

describe('Home', () => {
	it('loads a learner their live classes, streak and evaluation count', async () => {
		const { requests } = installFrappe((req) =>
			message(methodOf(req).endsWith('get_streak_info') ? {} : [{}, {}])
		)
		const wrapper = mountHome({ is_student: true })
		await flushPromises()
		expect(reads(requests).sort()).toEqual([
			'GET get_my_live_classes',
			'GET get_streak_info',
			'POST get_upcoming_evaluations',
		])
		const student = wrapper.findComponent({ name: 'StudentHome' })
		expect(student.props('evalCount')).toBe(2)
		expect(student.props('myLiveClasses').data).toHaveLength(2)
	})

	it('loads an instructor the admin lists instead', async () => {
		// swrv shares in-flight requests across apps; the learner test asked for the streak too.
		const { requests } = installFrappe(
			() => message([{ date: '2026-12-12' }]),
			{ swrConfig: { dedupingInterval: 0 } }
		)
		const wrapper = mountHome({ is_instructor: true })
		await flushPromises()
		expect(reads(requests).sort()).toEqual([
			'GET get_admin_evals',
			'GET get_admin_live_classes',
			'GET get_streak_info',
		])
		const admin = wrapper.findComponent({ name: 'AdminHome' })
		expect(admin.props('evals').data).toEqual([{ date: '2026-12-12' }])
	})
})

describe('LearnerWelcome', () => {
	it('says there is nothing to start once discovery finds nothing', async () => {
		const { requests } = installFrappe(() =>
			message({ courses: [], batches: [] })
		)
		const wrapper = mount(LearnerWelcome, {
			global: { provide: { $user: { data: {} } } },
		})
		await flushPromises()
		expect(reads(requests)).toEqual(['GET discover_home'])
		expect(wrapper.text()).toContain('Nothing to start yet.')
	})
})

describe('AdminHome', () => {
	it('asks for the AI status through a POST and counts the view once both answer', async () => {
		const { requests } = installFrappe(
			(req) =>
				message(
					methodOf(req).endsWith('ai_status')
						? { ready: false }
						: { items: [{ type: 'Batch', title: 'B', published: true }] }
				),
			{ swrConfig: { dedupingInterval: 0 } }
		)
		const wrapper = mount(AdminHome, {
			props: { liveClasses: { data: [] }, evals: { data: [] } },
			global: {
				provide: { $user: { data: { is_moderator: true } }, $dayjs: dayjs },
				stubs: {
					AdminWelcome: true,
					AiConnect: true,
					ResumeCard: true,
					TabButtons: true,
					BatchCard: true,
				},
			},
		})
		await flushPromises()
		expect(reads(requests).sort()).toEqual(['GET admin_home', 'POST ai_status'])
		expect(wrapper.findComponent({ name: 'AiConnect' }).exists()).toBe(true)
		expect(capture).toHaveBeenCalledWith(
			'home_viewed',
			expect.objectContaining({ role: 'admin', ai_ready: false })
		)
		expect(
			wrapper.findComponent({ name: 'TabButtons' }).props('modelValue')
		).toBe('Batch')
	})
})

describe('StudentHome', () => {
	it('counts the view once the learning list answers', async () => {
		installFrappe(() => message([{ type: 'Course', done: true, title: 'C' }]), {
			swrConfig: { dedupingInterval: 0 },
		})
		mount(StudentHome, {
			props: {
				myLiveClasses: { data: [] },
				streakInfo: { data: {} },
				evalCount: 0,
			},
			global: {
				provide: { $user: { data: {} } },
				stubs: { TabButtons: true, LearnerWelcome: true, RouterLink: true },
			},
		})
		await flushPromises()
		expect(capture).toHaveBeenCalledWith(
			'home_viewed',
			expect.objectContaining({ role: 'learner', done: 1, in_progress: 0 })
		)
	})
})
