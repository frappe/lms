import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, effectScope, h, ref } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'

interface FakeDialog {
	actions: { label: string; onClick: () => unknown }[]
	onCancel: () => void
}
const { dialogs } = vi.hoisted(() => ({ dialogs: [] as FakeDialog[] }))
vi.mock('frappe-ui', () => ({
	dialog: { confirm: (dialog: FakeDialog) => dialogs.push(dialog) },
}))

import {
	confirmUnsavedChanges,
	installDirtyGuard,
	useDirtyGuard,
	useUnsavedChangesGuard,
} from '@/composables/useDirtyGuard'

const isDirty = ref(false)
const isSaving = ref(false)
const save = vi.fn(async () => true)

async function answer(label: string) {
	const dialog = dialogs.at(-1)!
	if (label === 'dismiss') dialog.onCancel()
	else await dialog.actions.find((action) => action.label === label)!.onClick()
	await flushPromises()
}

beforeEach(() => {
	dialogs.length = 0
	isDirty.value = true
	isSaving.value = false
	save.mockReset().mockResolvedValue(true)
})

describe('leaving a page with unsaved changes', () => {
	const Editor = defineComponent({
		setup() {
			useUnsavedChangesGuard({
				isDirty: () => isDirty.value,
				isSaving: () => isSaving.value,
				save,
				param: 'courseName',
			})
			return () => h('div')
		},
	})
	const Blank = defineComponent({ render: () => h('div') })
	let wrapper: VueWrapper
	let router: ReturnType<typeof createRouter>
	const path = () => router.currentRoute.value.fullPath

	beforeEach(async () => {
		router = createRouter({
			history: createMemoryHistory(),
			routes: [
				{ path: '/courses', component: Blank },
				{ path: '/courses/:courseName', component: Editor },
				{ path: '/programs/:id', name: 'ProgramForm', component: Blank },
			],
		})
		router.push('/courses/c1#overview')
		await router.isReady()
		wrapper = mount(RouterView, { global: { plugins: [router] } })
	})
	afterEach(() => wrapper.unmount())

	it.each([
		['Stay', '/courses/c1#overview', 0],
		['dismiss', '/courses/c1#overview', 0],
		['Discard', '/courses', 0],
		['Save and leave', '/courses', 1],
	])('on %s ends at %s, saving %i times', async (choice, landing, saves) => {
		const leaving = router.push('/courses')
		await flushPromises()
		await answer(choice)
		await leaving
		expect(path()).toBe(landing)
		expect(save).toHaveBeenCalledTimes(saves)
	})

	it('stays when Save and leave could not save', async () => {
		save.mockResolvedValue(false)
		const leaving = router.push('/courses')
		await flushPromises()
		await answer('Save and leave')
		await leaving
		expect(path()).toBe('/courses/c1#overview')
	})

	it('asks before another course of the same page', async () => {
		const leaving = router.push('/courses/c2')
		await flushPromises()
		expect(dialogs).toHaveLength(1)
		await answer('Stay')
		await leaving
	})

	it.each([
		['when nothing changed', '/courses', () => (isDirty.value = false)],
		['while a save is in flight', '/courses', () => (isSaving.value = true)],
		[
			'for a tab or query of the same course',
			'/courses/c1?studentView=1#settings',
			() => {},
		],
		['for a modal form over the page', '/programs/p1', () => {}],
	])('does not ask %s', async (_, to, arrange) => {
		arrange()
		await router.push(to)
		expect(dialogs).toHaveLength(0)
		expect(path()).toBe(to)
	})

	it('warns on reload only while there are edits and the page is there', () => {
		const reload = () => {
			const event = new Event('beforeunload', { cancelable: true })
			window.dispatchEvent(event)
			return event.defaultPrevented
		}
		expect(reload()).toBe(true)
		isDirty.value = false
		expect(reload()).toBe(false)
		isDirty.value = true
		wrapper.unmount()
		expect(reload()).toBe(false)
		wrapper = mount(Blank)
	})
})

describe('confirmUnsavedChanges, before student view', () => {
	const discard = vi.fn()

	it.each([
		['Discard', true, 0, 1],
		['Save and leave', true, 1, 0],
		['Stay', false, 0, 0],
	])('on %s goes ahead: %s', async (choice, ahead, saves, discards) => {
		discard.mockClear()
		const result = confirmUnsavedChanges({
			isDirty: () => true,
			isSaving: () => false,
			save,
			discard,
		})
		await flushPromises()
		await answer(choice)
		await expect(result).resolves.toBe(ahead)
		expect(save).toHaveBeenCalledTimes(saves)
		expect(discard).toHaveBeenCalledTimes(discards)
	})
})

describe('the settings dirty guard', () => {
	it('lets a query change through and asks before another page', async () => {
		let guard!: (to: unknown, from: unknown) => Promise<boolean>
		const confirm = vi.fn(async () => false)
		installDirtyGuard(
			{ beforeEach: (fn: typeof guard) => ((guard = fn), () => {}) } as never,
			confirm
		)
		const scope = effectScope()
		scope.run(() => useDirtyGuard(() => true))
		const here = { path: '/courses', hash: '#settings/general' }

		expect(await guard(here, here)).toBe(true)
		expect(confirm).not.toHaveBeenCalled()
		expect(await guard({ ...here, path: '/batches' }, here)).toBe(false)
		expect(confirm).toHaveBeenCalledOnce()
		scope.stop()
	})
})
