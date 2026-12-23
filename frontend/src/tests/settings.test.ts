import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { computed, defineComponent, h, ref, type ComputedRef } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'

const { store, user, grants } = vi.hoisted(() => ({
	store: { isSettingsOpen: false, activeTab: null as string | null },
	user: { data: {} as Record<string, unknown> },
	grants: { readsLmsSettings: true },
}))
vi.mock('@/stores/settings', async () => {
	const { reactive } = await import('vue')
	const reactiveStore = reactive(store)
	return { useSettings: () => reactiveStore }
})
vi.mock('@/stores/user', () => ({ usersStore: () => ({ userResource: user }) }))
vi.mock('@/data/can', () => ({
	can: (doctype: string) =>
		doctype !== 'LMS Settings' || grants.readsLmsSettings,
	useCan: () => ({ isLoading: { value: false } }),
}))
// The tree imports every settings page; these two only need to resolve.
vi.mock('@framework/ui/telemetry/index', () => ({}))
vi.mock('@framework/ui/components/Onboarding/index', () => ({}))

import {
	pushSettingsHash,
	useSettingsHash,
} from '@/composables/useSettingsHash'
import {
	canOpenSettings,
	isGroupVisible,
	settingsTree,
} from '@/components/Settings/settings'
import type { SettingsRoutableGroup } from '@/types/settingsSchema'

describe('the settings tree', () => {
	afterEach(() => (grants.readsLmsSettings = true))

	const items = settingsTree.flatMap((group) => group.items)

	// Settings.vue shows a group by its audience, then each item by its condition.
	const visibleSlugs = () =>
		settingsTree
			.filter(isGroupVisible)
			.flatMap((group) => group.items)
			.filter((item) => !item.condition || item.condition())
			.map((item) => item.slug)

	it.each([
		[
			{
				can_manage_learning: true,
				can_review_assessments: true,
				can_manage_settings: true,
			},
			['email-accounts', 'lesson-embeds', 'google-calendar', 'google-meet'],
		],
		[
			{ can_manage_learning: true, can_review_assessments: true },
			['lesson-embeds', 'google-meet'],
		],
	])('shows %o the gated pages %o', (roles, gated) => {
		user.data = roles
		const shown = visibleSlugs()
		const all = [
			'email-accounts',
			'lesson-embeds',
			'google-calendar',
			'google-meet',
		]
		expect(all.filter((slug) => shown.includes(slug))).toEqual(gated)
	})

	it.each([true, false])(
		'lets a user open settings when reading LMS Settings is %s, whatever the role flags',
		(may) => {
			grants.readsLmsSettings = may
			user.data = { can_manage_learning: !may, can_manage_settings: !may }
			expect(canOpenSettings()).toBe(may)
		},
	)

	it('gives every item a unique, URL-safe slug', () => {
		const slugs = items.map((item) => item.slug)
		expect(slugs.every((slug) => /^[a-z]+(-[a-z]+)*$/.test(slug))).toBe(true)
		expect(new Set(slugs).size).toBe(slugs.length)
	})

	it('never shows the same field on two pages, so no field saves twice', () => {
		const names = items.flatMap((item) =>
			item.page.kind === 'fields'
				? item.page.sections.flatMap((section) =>
						section.fields.flatMap((field) =>
							field.type === 'checkboxGroup'
								? field.options.map((option) => option.name)
								: [field.name],
						),
					)
				: [],
		)
		expect(new Set(names).size).toBe(names.length)
	})

	// #3023: the Currency picker gave LMS roles a 403.
	it('searches every Currency link through the LMS query', () => {
		const currencyLinks = items
			.flatMap((item) =>
				item.page.kind === 'fields' ? item.page.sections : [],
			)
			.flatMap((section) => section.fields)
			.filter((field) => field.type === 'link' && field.doctype === 'Currency')
		expect(currencyLinks).not.toHaveLength(0)
		for (const field of currencyLinks)
			expect(field).toHaveProperty(
				'query',
				'lms.lms.payments.gateways.search_currencies',
			)
	})
})

const tabs = computed<SettingsRoutableGroup[]>(() => [
	{
		label: 'Configuration',
		items: [
			{ label: 'General', slug: 'general' },
			{ label: 'Badges', slug: 'badges', records: true },
		],
	},
	{
		label: 'Users',
		items: [{ label: 'Users', slug: 'members' }],
	},
	{
		label: 'Customize',
		items: [{ label: 'Branding', slug: 'branding' }],
	},
])

const item = (slug: string) =>
	tabs.value.flatMap((tab) => tab.items).find((i) => i.slug === slug)!

// The store is module-level; a host left mounted from a previous test would keep
// reacting to it and drive its own router. Track and unmount.
let wrapper: VueWrapper | null = null

async function setup(
	initial = '/courses',
	source: ComputedRef<SettingsRoutableGroup[]> = tabs,
	isPending?: () => boolean,
) {
	const router = createRouter({
		history: createMemoryHistory(),
		routes: [{ path: '/courses', component: { template: '<div />' } }],
	})
	router.push(initial)
	await router.isReady()

	let api: ReturnType<typeof useSettingsHash>
	const Host = defineComponent({
		setup() {
			api = useSettingsHash(source, isPending)
			return () => h('div')
		},
	})
	wrapper = mount(Host, { global: { plugins: [router] } })
	await flushPromises()
	return { router: router as Router, api: api! }
}

beforeEach(() => {
	store.isSettingsOpen = false
	store.activeTab = null
})

afterEach(() => {
	wrapper?.unmount()
	wrapper = null
})

describe('the settings hash', () => {
	it.each([
		{ hash: '' },
		// A bare '#settings' is the batch/course detail pages' own Settings tab —
		// those pages address their tabs as '#<label>'. It must not open the modal.
		{ hash: '#settings' },
		// Other pages' tab hashes are left alone.
		{ hash: '#students' },
	])('stays closed on /courses with hash $hash', async ({ hash }) => {
		const { router, api } = await setup(`/courses${hash}`)
		expect(api.isOpen.value).toBe(false)
		expect(api.activeTab.value).toBe(null)
		expect(store.isSettingsOpen).toBe(false)
		expect(router.currentRoute.value.hash).toBe(hash)
	})

	it('falls back once the tabs arrive, when they load after the hash', async () => {
		const loaded = ref(false)
		const asyncTabs = computed<SettingsRoutableGroup[]>(() =>
			loaded.value ? tabs.value : [],
		)

		const { router, api } = await setup('/courses#settings/nope', asyncTabs)
		expect(api.activeTab.value).toBe(null)
		expect(router.currentRoute.value.hash).toBe('#settings/nope')

		loaded.value = true
		await flushPromises()

		expect(api.activeTab.value?.label).toBe('General')
		expect(router.currentRoute.value.hash).toBe('#settings/general')
	})

	it('keeps a deep link while permissions are pending, then resolves it', async () => {
		const pending = ref(true)
		const gated = ref(false)
		const gatedTabs = computed<SettingsRoutableGroup[]>(() => [
			{
				label: 'Communication',
				items: [
					{ label: 'General', slug: 'general' },
					...(gated.value
						? [{ label: 'Email Template', slug: 'email-template' }]
						: []),
				],
			},
		])

		const { router } = await setup(
			'/courses#settings/email-template',
			gatedTabs,
			() => pending.value,
		)
		expect(router.currentRoute.value.hash).toBe('#settings/email-template')

		gated.value = true
		pending.value = false
		await flushPromises()
		expect(router.currentRoute.value.hash).toBe('#settings/email-template')
	})

	it('closes in one step after several tab switches', async () => {
		const { router, api } = await setup('/courses')

		pushSettingsHash(router, 'general')
		await flushPromises()
		api.selectTab(item('members'))
		await flushPromises()
		api.selectTab(item('branding'))
		await flushPromises()
		expect(router.currentRoute.value.hash).toBe('#settings/branding')

		api.close()
		await flushPromises()
		expect(api.isOpen.value).toBe(false)
		expect(router.currentRoute.value.hash).toBe('')
		expect(router.currentRoute.value.path).toBe('/courses')
		expect(store.isSettingsOpen).toBe(false)
	})

	it('closing a deep link replaces the hash instead of leaving the app', async () => {
		const { router, api } = await setup('/courses#settings/branding')
		const back = vi.spyOn(router, 'go')

		api.close()
		await flushPromises()
		expect(back).not.toHaveBeenCalled()
		expect(router.currentRoute.value.hash).toBe('')
		expect(router.currentRoute.value.path).toBe('/courses')
	})

	it('keeps a record name that contains a slash whole', async () => {
		const { router, api } = await setup('/courses#settings/badges')
		api.selectRecord('Sales/Support')
		await flushPromises()
		expect(router.currentRoute.value.hash).toBe(
			'#settings/badges/Sales/Support',
		)
		expect(api.activeRecord.value).toBe('Sales/Support')
	})

	it('drops a record once when two drops race in the same tick', async () => {
		const { router, api } = await setup('/courses')

		pushSettingsHash(router, 'badges')
		await flushPromises()
		api.selectRecord('BDG-9999')
		await flushPromises()
		expect(router.options.history.state.settingsDepth).toBe(2)

		const go = vi.spyOn(router, 'go')
		api.selectRecord(null, { replace: true })
		api.selectRecord(null, { replace: true })
		await flushPromises()

		expect(go).toHaveBeenCalledTimes(1)
		expect(router.currentRoute.value.hash).toBe('#settings/badges')
		expect(api.isOpen.value).toBe(true)
	})

	it('pops once when two dismisses arrive before the first lands', async () => {
		const { router, api } = await setup('/courses')

		pushSettingsHash(router, 'badges')
		await flushPromises()
		api.selectRecord('badge-1')
		await flushPromises()
		expect(router.currentRoute.value.hash).toBe('#settings/badges/badge-1')
		expect(router.options.history.state.settingsDepth).toBe(2)

		// createMemoryHistory applies go() synchronously; stubbing it models a real
		// browser's async go(), where the dialog is still open for the second dismiss.
		const go = vi.spyOn(router, 'go').mockImplementation(() => {})
		api.close()
		api.close()

		expect(go).toHaveBeenCalledTimes(1)
		expect(go).toHaveBeenCalledWith(-2)
	})

	it('still closes after an earlier dismiss was refused', async () => {
		const { router, api } = await setup('/courses')

		pushSettingsHash(router, 'badges')
		await flushPromises()
		api.selectRecord('badge-1')
		await flushPromises()
		expect(router.currentRoute.value.hash).toBe('#settings/badges/badge-1')

		const refuse = router.beforeEach(() => false)
		api.close()
		await flushPromises()
		expect(router.currentRoute.value.hash).toBe('#settings/badges/badge-1')

		refuse()
		api.close()
		await flushPromises()

		expect(api.isOpen.value).toBe(false)
		expect(router.currentRoute.value.hash).toBe('')
	})
})
