/**
 * Settings > Lesson embeds. Only the server seam (`createResource`, `call`),
 * `toast` and the Dialog shell are replaced; cards, switches and fields ship.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { BUILTIN_PROVIDERS } from '@/utils/embeds/providers'

const GET = 'lms.lms.embeds.get_embed_settings'
const SAVE = 'lms.lms.embeds.save_embed_settings'

vi.hoisted(() => {
	// rowActions reaches @/utils, which pulls in plyr; plyr reads matchMedia on import.
	window.matchMedia ??= (() => ({
		matches: false,
		addEventListener: () => {},
		removeEventListener: () => {},
	})) as unknown as typeof window.matchMedia
})

const server = vi.hoisted(() => ({
	data: null as any,
	saveError: null as unknown,
	call: null as any,
	toast: { error: () => {}, success: () => {} } as any,
	settingsReload: null as any,
	user: {} as Record<string, unknown>,
}))

vi.mock('frappe-ui', async () => {
	const actual = (await vi.importActual('frappe-ui')) as Record<string, unknown>
	const { reactive } = await import('vue')
	return {
		...actual,
		createResource: (options: { url: string }) => {
			const resource = reactive({
				url: options.url,
				data: structuredClone(server.data),
				loading: false,
				error: null,
				reload: () => Promise.resolve(resource.data),
				setData: (data: unknown) => (resource.data = data),
			})
			return resource
		},
		call: (...args: unknown[]) => server.call(...args),
		toast: {
			error: (...args: unknown[]) => server.toast.error(...args),
			success: (...args: unknown[]) => server.toast.success(...args),
		},
		Dialog: {
			props: ['open', 'title', 'actions'],
			emits: ['update:open'],
			template: `
				<div v-if="open" data-testid="dialog">
					<div data-testid="dialog-title">{{ title }}</div>
					<slot />
				</div>
			`,
		},
	}
})

vi.mock('@/stores/settings', () => ({
	useSettings: () => ({ settings: { reload: server.settingsReload } }),
}))

vi.mock('@/stores/user', () => ({
	usersStore: () => ({ userResource: { data: server.user } }),
}))

vi.mock('@/components/Layouts/settings/desktop/SettingsLayout.vue', () => ({
	default: {
		props: ['title'],
		template:
			'<div><h1>{{ title }}</h1><slot name="header-actions" /><slot /></div>',
	},
}))

import LessonEmbeds from '@/components/Settings/LessonEmbeds/LessonEmbeds.vue'
import { canManageLessonEmbeds } from '@/components/Settings/LessonEmbeds/lessonEmbeds'

const settingsData = () => ({
	builtin: BUILTIN_PROVIDERS.map((provider) => ({
		key: provider.key,
		enabled: true,
		lessons: provider.key === 'vimeo' ? 2 : 0,
	})),
	trusted: [
		{
			name: 'row-1',
			title: 'Figma',
			url_pattern: 'https://www.figma.com/file/*',
			enabled: true,
			lessons: 1,
		},
	],
})

const build = () =>
	mount(LessonEmbeds, {
		attachTo: document.body,
		global: { mocks: { __: (message: string) => __(message) } },
	})

const card = (wrapper: ReturnType<typeof build>, key: string) =>
	wrapper.get(`[data-testid="embed-card-${key}"]`)

beforeEach(() => {
	server.data = settingsData()
	server.saveError = null
	server.call = vi.fn(async (url: string, params: any) => {
		if (url !== SAVE) throw new Error(`unexpected ${url}`)
		if (server.saveError) throw server.saveError
		return {
			builtin: server.data.builtin.map((row: any) => ({
				...row,
				enabled: !params.disabled_services.includes(row.key),
			})),
			trusted: params.trusted_embeds.map((row: any) => ({
				...row,
				lessons: 0,
			})),
		}
	})
	server.toast = { error: vi.fn(), success: vi.fn() }
	server.settingsReload = vi.fn()
	server.user = { is_moderator: true }
})

describe('Lesson embeds settings', () => {
	it('groups built-in cards by category with their lesson counts', () => {
		const wrapper = build()
		for (const category of ['Video', 'Documents', 'Code']) {
			const group = wrapper.get(`[data-testid="embed-group-${category}"]`)
			const keys = BUILTIN_PROVIDERS.filter(
				(provider) =>
					provider.category === category && !provider.sharesSwitchWith
			).map((provider) => provider.key)
			expect(group.findAll('[data-testid^="embed-card-"]')).toHaveLength(
				keys.length
			)
		}
		expect(card(wrapper, 'vimeo').text()).toContain('In 2 lessons')
		expect(card(wrapper, 'vimeo').text()).not.toContain('Configure')
		expect(card(wrapper, 'trusted-0').text()).toContain(
			'https://www.figma.com/file/*'
		)
		wrapper.unmount()
	})

	it('posts the disabled service when a built-in is switched off', async () => {
		const wrapper = build()
		await card(wrapper, 'vimeo').get('[role="switch"]').trigger('click')
		await flushPromises()

		expect(server.call).toHaveBeenCalledWith(
			SAVE,
			expect.objectContaining({ disabled_services: ['vimeo'] })
		)
		expect(server.settingsReload).toHaveBeenCalled()
		expect(card(wrapper, 'vimeo').text()).toContain('Off')
		wrapper.unmount()
	})

	it('shows both Google Slides keys as one card with their lessons added', () => {
		server.data.builtin.find((row: any) => row.key === 'slides').lessons = 1
		server.data.builtin.find((row: any) => row.key === 'slidesPublic').lessons = 3
		const wrapper = build()
		const slidesCards = wrapper
			.findAll('[data-testid^="embed-card-"]')
			.filter((element) => element.text().includes('Google Slides'))
		expect(slidesCards).toHaveLength(1)
		expect(card(wrapper, 'slides').text()).toContain('In 4 lessons')
		expect(wrapper.find('[data-testid="embed-card-slidesPublic"]').exists()).toBe(
			false
		)
		wrapper.unmount()
	})

	it('switches both Google Slides keys off together', async () => {
		const wrapper = build()
		await card(wrapper, 'slides').get('[role="switch"]').trigger('click')
		await flushPromises()

		expect(server.call).toHaveBeenCalledWith(
			SAVE,
			expect.objectContaining({
				disabled_services: ['slides', 'slidesPublic'],
			})
		)
		expect(card(wrapper, 'slides').text()).toContain('Off')
		wrapper.unmount()
	})

	it('rolls both Google Slides keys back when the save fails', async () => {
		server.saveError = new Error('nope')
		const wrapper = build()
		await card(wrapper, 'slides').get('[role="switch"]').trigger('click')
		await flushPromises()

		const rows = wrapper.vm.$.setupState.resource.data.builtin.filter(
			(row: any) => row.key.startsWith('slides')
		)
		expect(rows.map((row: any) => Boolean(row.enabled))).toEqual([true, true])
		expect(server.toast.error).toHaveBeenCalled()
		wrapper.unmount()
	})

	it('locks every switch and button while a save is pending', async () => {
		let resolveSave!: (value: unknown) => void
		const respond = server.call
		server.call = vi.fn(
			(url: string, params: any) =>
				new Promise((resolve) => {
					resolveSave = () => resolve(respond(url, params))
				})
		)
		const wrapper = build()
		await card(wrapper, 'vimeo').get('[role="switch"]').trigger('click')

		const youtube = card(wrapper, 'youtube').get('[role="switch"]')
		expect(youtube.attributes('disabled')).toBeDefined()
		expect(
			card(wrapper, 'trusted-0')
				.get('[data-testid="embed-configure"]')
				.attributes('disabled')
		).toBeDefined()
		expect(
			wrapper.get('[data-testid="new-embed"]').attributes('disabled')
		).toBeDefined()
		await youtube.trigger('click')
		expect(server.call).toHaveBeenCalledTimes(1)

		resolveSave(undefined)
		await flushPromises()
		expect(
			card(wrapper, 'youtube').get('[role="switch"]').attributes('disabled')
		).toBeUndefined()
		expect(
			wrapper.get('[data-testid="new-embed"]').attributes('disabled')
		).toBeUndefined()
		wrapper.unmount()
	})

	it('shows a loading state until the settings arrive', () => {
		server.data = null
		const wrapper = build()
		expect(wrapper.find('[data-testid="embeds-loading"]').exists()).toBe(true)
		expect(wrapper.find('[data-testid^="embed-group-"]').exists()).toBe(false)
		wrapper.unmount()
	})

	it('rolls the switch back and toasts when the save is rejected', async () => {
		server.saveError = { messages: ['Not permitted'] }
		const wrapper = build()
		const toggle = card(wrapper, 'vimeo').get('[role="switch"]')
		await toggle.trigger('click')
		await flushPromises()

		expect(toggle.attributes('aria-checked')).toBe('true')
		expect(server.toast.error).toHaveBeenCalledWith('Not permitted')
		expect(server.settingsReload).not.toHaveBeenCalled()
		wrapper.unmount()
	})

	it('adds a trusted embed from the New embed dialog', async () => {
		const wrapper = build()
		await wrapper.get('[data-testid="new-embed"]').trigger('click')
		await wrapper.get('input[data-testid="embed-title"]').setValue('Genially')
		await wrapper
			.get('input[data-testid="embed-pattern"]')
			.setValue('https://view.genial.ly/*')
		await wrapper.get('[data-testid="embed-save"]').trigger('click')
		await flushPromises()

		const params = server.call.mock.calls[0][1]
		expect(params.trusted_embeds).toEqual([
			{
				name: 'row-1',
				title: 'Figma',
				url_pattern: 'https://www.figma.com/file/*',
				enabled: true,
			},
			{
				title: 'Genially',
				url_pattern: 'https://view.genial.ly/*',
				enabled: true,
			},
		])
		expect(wrapper.find('[data-testid="dialog"]').exists()).toBe(false)
		expect(card(wrapper, 'trusted-1').text()).toContain('Genially')
		wrapper.unmount()
	})

	it('keeps the dialog open with the server message on a validation error', async () => {
		server.saveError = {
			exc_type: 'ValidationError',
			messages: ['URL pattern must start with https://'],
		}
		const wrapper = build()
		await card(wrapper, 'trusted-0')
			.get('[data-testid="embed-configure"]')
			.trigger('click')
		await wrapper
			.get('input[data-testid="embed-pattern"]')
			.setValue('http://www.figma.com/*')
		await wrapper.get('[data-testid="embed-save"]').trigger('click')
		await flushPromises()

		const dialog = wrapper.get('[data-testid="dialog"]')
		expect(dialog.text()).toContain('URL pattern must start with https://')
		expect(server.toast.error).not.toHaveBeenCalled()
		expect(card(wrapper, 'trusted-0').text()).toContain(
			'https://www.figma.com/file/*'
		)
		wrapper.unmount()
	})

	it('deletes a trusted embed from its dialog', async () => {
		const wrapper = build()
		await card(wrapper, 'trusted-0')
			.get('[data-testid="embed-configure"]')
			.trigger('click')
		await wrapper.get('[data-testid="embed-delete"]').trigger('click')
		await flushPromises()

		expect(server.call.mock.calls[0][1].trusted_embeds).toEqual([])
		expect(wrapper.find('[data-testid="embed-card-trusted-0"]').exists()).toBe(
			false
		)
		wrapper.unmount()
	})
})

describe('canManageLessonEmbeds', () => {
	it('allows moderators and system managers only', () => {
		server.user = { is_moderator: true }
		expect(canManageLessonEmbeds()).toBe(true)
		server.user = { is_system_manager: true }
		expect(canManageLessonEmbeds()).toBe(true)
		server.user = { is_student: true }
		expect(canManageLessonEmbeds()).toBe(false)
	})
})
