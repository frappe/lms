/**
 * SetupPreview.vue: the app as it is being set up, beside the setup questions.
 * Its pages stay grey; the answers show in the frame around them. frappe-ui is
 * stubbed so the test reads what the preview hands each part.
 */
import { describe, expect, it, vi } from 'vitest'
import { defineComponent, h } from 'vue'
import { mount } from '@vue/test-utils'

const passthrough = (name: string, props: string[] = []) =>
	defineComponent({
		name,
		props,
		setup:
			(_props, { slots }) =>
			() =>
				h('div', { 'data-stub': name }, slots.default?.()),
	})

vi.mock('frappe-ui', () => ({
	Button: defineComponent({
		name: 'Button',
		setup:
			(_props, { slots, attrs }) =>
			() =>
				h('button', { class: attrs.class }, slots.default?.()),
	}),
	ItemListRow: passthrough('ItemListRow', ['active']),
	Select: passthrough('Select'),
	Popover: defineComponent({
		name: 'Popover',
		props: ['open'],
		setup:
			(props, { slots }) =>
			() =>
				h('div', [slots.trigger?.(), props.open ? slots.default?.() : null]),
	}),
	Sidebar: passthrough('Sidebar', ['collapsed', 'ariaLabel']),
	SidebarHeader: passthrough('SidebarHeader', ['title', 'subtitle']),
	SidebarItem: passthrough('SidebarItem', ['label', 'icon', 'active']),
}))
vi.mock('@framework/ui/components/SetupFlow/index', () => ({
	SetupPreviewLogin: passthrough('SetupPreviewLogin', [
		'email',
		'passwordLength',
		'emailLink',
		'labels',
	]),
	SetupPreviewSwap: passthrough('SetupPreviewSwap'),
}))
vi.mock('@/components/Setup/SetupPreviewPage.vue', () => ({
	default: defineComponent({
		name: 'SetupPreviewPage',
		props: ['batches'],
		setup:
			(_props, { slots }) =>
			() =>
				h('div', [slots.actions?.()]),
	}),
}))
vi.mock('@/components/Layouts/settings/desktop/SettingsList.vue', () => ({
	default: passthrough('SettingsList', ['title', 'rows', 'columns']),
}))
vi.mock('@/components/Settings/Members/members', () => ({
	memberColumns: () => [{ key: 'member' }, { key: 'actions' }],
	roleOptions: () => [],
}))
vi.mock('@/utils', () => ({
	convertToTitleCase: (text: string) => text,
	getSidebarLinks: () => [
		{ label: 'General', items: [{ label: 'Home', icon: 'Home', to: 'Home' }] },
		{
			label: 'Learning',
			items: [
				{ label: 'Courses', icon: 'BookOpen', to: 'Courses' },
				{ label: 'Batches', icon: 'Users', to: 'Batches' },
			],
		},
	],
}))

type Preview = Awaited<ReturnType<typeof preview>>

async function preview(props: Record<string, unknown>) {
	const { default: SetupPreview } =
		await import('@/components/Setup/SetupPreview.vue')
	return mount(SetupPreview, {
		props: { step: { type: 'tags' }, answers: {}, ...props },
		global: {
			stubs: { LMSLogo: true, SidebarCollapseButton: true },
			mocks: { __: (text: string) => text },
		},
	})
}

const shownLinks = (wrapper: Preview) =>
	wrapper
		.findAllComponents({ name: 'SidebarItem' })
		.map((item) => item.props('label'))
const brandHovered = (wrapper: Preview) =>
	wrapper
		.findComponent({ name: 'SidebarHeader' })
		.element.parentElement!.classList.contains('bg-surface-gray-3')
const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

describe('SetupPreview', () => {
	it('shows the sign-in page, with only the typed length, on the password step', async () => {
		const wrapper = await preview({
			step: { type: 'password' },
			email: 'owner@example.com',
			passwordLength: 5,
		})
		const login = wrapper.findComponent({ name: 'SetupPreviewLogin' })

		expect(login.props('email')).toBe('owner@example.com')
		expect(login.props('passwordLength')).toBe(5)
		expect(login.props('emailLink')).toBe(false)
		expect(wrapper.findComponent({ name: 'Sidebar' }).exists()).toBe(false)
	})

	it('keeps the name and owner in the sidebar, lit only while the brand step is open', async () => {
		const brand = await preview({
			step: { name: 'brand', type: 'brand' },
			userName: 'Trial Owner',
			brandName: 'Acme Academy ',
		})

		expect(
			brand.findComponent({ name: 'SidebarHeader' }).props()
		).toMatchObject({ title: 'Acme Academy', subtitle: 'Trial Owner' })
		expect(brandHovered(brand)).toBe(true)

		const later = await preview({
			step: { name: 'usage_context', type: 'tags' },
			brandName: 'Acme Academy',
		})
		expect(later.findComponent({ name: 'SidebarHeader' }).props('title')).toBe(
			'Acme Academy'
		)
		expect(brandHovered(later)).toBe(false)
	})

	it('keeps every page grey, with no sidebar link until the goal names one', async () => {
		const wrapper = await preview({ answers: { usage_context: 'School' } })

		expect(shownLinks(wrapper)).toEqual([])
		expect(
			wrapper.findComponent({ name: 'SetupPreviewPage' }).props('batches')
		).toBe(false)
	})

	it('shows the page setup opens on once the goal is chosen', async () => {
		const course = await preview({
			answers: { first_milestone: 'Launch a paid course' },
		})
		expect(shownLinks(course)).toEqual(['Courses'])

		const batch = await preview({
			answers: { first_milestone: 'Onboard my existing learners' },
		})
		expect(shownLinks(batch)).toEqual(['Batches'])
		expect(
			batch.findComponent({ name: 'SetupPreviewPage' }).props('batches')
		).toBe(true)
	})

	it('opens the Import menu on the tool question and points at where the pick starts', async () => {
		const step = { name: 'current_tool', type: 'tags' }
		const menu = (wrapper: Preview) =>
			wrapper
				.findAllComponents({ name: 'ItemListRow' })
				.map((row) => [row.text(), row.props('active')])
		const ringed = (wrapper: Preview) =>
			wrapper
				.findAll('button')
				.filter((button) => button.classes('ring-2'))
				.map((button) => button.text())

		const asked = await preview({ step })
		// The menu opens after the lit button is pressed, so it reads as a click.
		expect(menu(asked)).toEqual([])
		await wait(700)
		expect(menu(asked)).toEqual([
			['Import from a spreadsheet', false],
			['Import via ZIP', false],
		])
		expect(ringed(asked)).toEqual(['Import'])

		const sheets = await preview({ step, answers: { current_tool: 'Notion' } })
		await wait(700)
		expect(menu(sheets)[0]).toEqual(['Import from a spreadsheet', true])

		const scratch = await preview({
			step,
			answers: { current_tool: 'No LMS yet' },
		})
		await wait(700)
		expect(menu(scratch)).toEqual([])
		expect(ringed(scratch)).toEqual(['New Course'])

		const after = await preview({ answers: { current_tool: 'Moodle' } })
		await wait(700)
		expect(menu(after)).toEqual([])

		// Back from the Batches goal: Import belongs to the Courses header.
		const batches = await preview({
			step,
			answers: { first_milestone: 'Onboard my existing learners' },
		})
		await wait(700)
		expect(menu(batches)).toEqual([])
		expect(ringed(batches)).toEqual([])
	})

	it('lists the owner and each person invited in Settings > Users once an email is typed', async () => {
		const wrapper = await preview({
			step: { name: 'invite_team', type: 'invite' },
			userName: 'Trial Owner',
			email: 'owner@example.com',
			invitees: [
				{ email: 'michelle.dsouza@example.com', role: 'Course Creator' },
			],
		})
		const list = wrapper.findComponent({ name: 'SettingsList' })

		expect(list.props('rows')).toEqual([
			{
				name: 'owner@example.com',
				full_name: 'Trial Owner',
				email: 'owner@example.com',
				roles: ['Moderator', 'Course Creator'],
			},
			{
				name: 'michelle.dsouza@example.com',
				full_name: 'Michelle Dsouza',
				email: 'michelle.dsouza@example.com',
				roles: ['Course Creator'],
			},
		])
		// Rows in a preview have nothing to act on.
		expect(list.props('columns')).toEqual([{ key: 'member' }, { key: 'actions' }])
		const invite = { name: 'invite_team', type: 'invite' }
		const users = async (props: Record<string, unknown>) =>
			(await preview(props)).findComponent({ name: 'SettingsList' }).exists()
		// Arriving on the step, or choosing the goal before it, opens nothing.
		expect(await users({ step: invite })).toBe(false)
		// The first key does, before the email is valid.
		expect(await users({ step: invite, inviteTyped: true })).toBe(true)
		expect(await users({ step: { name: 'brand', type: 'brand' } })).toBe(false)
	})
})
