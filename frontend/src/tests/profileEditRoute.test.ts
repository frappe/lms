import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter, type Router } from 'vue-router'
import { reactive } from 'vue'
import { toast } from 'frappe-ui'

const { createResourceMock, passthrough } = vi.hoisted(() => {
	// @/utils pulls in plyr, which touches matchMedia at import time.
	window.matchMedia ??= (() => ({
		matches: false,
		addEventListener: () => {},
		removeEventListener: () => {},
	})) as unknown as typeof window.matchMedia
	return {
		createResourceMock: vi.fn(),
		passthrough: {
			inheritAttrs: false,
			template: `<div><slot name="icon" /><slot /></div>`,
		},
	}
})

vi.mock('@/stores/settings', () => ({ useSettings: () => ({}) }))
vi.mock('@/stores/user', () => ({ usersStore: () => ({ userResource: {} }) }))
vi.mock('@/stores/session', () => ({
	sessionStore: () => ({ user: {}, brand: {} }),
}))

// Stubbed so tests control createResource/call responses without a network.
vi.mock('frappe-ui', () => ({
	createResource: createResourceMock,
	call: vi.fn(),
	usePageMeta: vi.fn(),
	toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
	Dialog: {
		name: 'Dialog',
		props: ['open', 'title', 'size'],
		emits: ['update:open'],
		template: `<div v-if="open" role="dialog"><slot name="title" /><slot /><slot name="actions" /></div>`,
	},
	Button: {
		inheritAttrs: false,
		template: `<button v-bind="$attrs"><slot name="icon" /><slot /></button>`,
	},
	// Emits for real: clearing a field is the only way to reach the form's
	// empty-vs-null comparison. `data-label` lets a test address one field.
	FormControl: {
		name: 'FormControl',
		props: ['modelValue', 'label', 'type', 'required', 'options'],
		emits: ['update:modelValue'],
		template: `<label>{{ label }}<input :data-label="label" :value="modelValue" @input="$emit('update:modelValue', $event.target.value)" /></label>`,
	},
	Badge: passthrough,
	TabButtons: passthrough,
	Tooltip: passthrough,
}))

const { stub } = vi.hoisted(() => ({
	stub: () => ({ default: { render: () => null } }),
}))
vi.mock('@/components/Controls/Link.vue', stub)
vi.mock('@/components/Controls/Uploader.vue', stub)
<<<<<<< HEAD
vi.mock('@/components/RichTextEditor.vue', stub)
vi.mock('@/components/Layouts/PageHeader.vue', stub)
=======
// Named so a test can stand in for the editor and send what it sends: the
// content arrives through `change`, not v-model.
vi.mock('@/components/RichTextEditor.vue', () => ({
	default: {
		name: 'RichTextEditor',
		props: ['content'],
		emits: ['change'],
		render: () => null,
	},
}))
vi.mock('@/components/Layouts/pages/PageHeader.vue', stub)
>>>>>>> daad56c (fix(profile): treat an emptied Bio as empty, not as editor markup)
// Rendered rather than nulled: the form's Save carries its data-testid on this
// component, so a null stub takes the button out of the DOM entirely.
vi.mock('@/components/HeaderButton.vue', () => ({
	default: {
		props: ['label'],
		emits: ['click'],
		template: `<button @click="$emit('click', $event)">{{ label }}</button>`,
	},
}))
vi.mock('@/components/Modals/EditCoverImage.vue', stub)
vi.mock('@/components/UserAvatar.vue', stub)
vi.mock('@/components/NoPermission.vue', stub)
vi.mock('@/pages/NotFound.vue', stub)

// The REAL route table, not a copy: a reimplemented table would only prove that
// vue-router nests what you tell it to nest.
import { routes } from '@/routes'
// Imported statically as well as through the table's lazy `() => import(...)`,
// for the same reason chapterRoute.test.ts does it: a cold transform started by
// a navigation overruns the timeout under a parallel suite run.
import ProfileEditForm from '@/pages/Forms/ProfileEditForm.vue'
import Profile from '@/pages/Profile.vue'

const USERNAME = 'johndoe'

const profileResource = reactive({
	data: null as Record<string, unknown> | null,
	loading: false,
	fetched: true,
	error: null,
	reload: vi.fn(),
})

createResourceMock.mockImplementation(() =>
	reactive({ loading: false, submit: vi.fn(), reload: vi.fn(), data: null }),
)

const makeRouter = (): Router =>
	createRouter({ history: createMemoryHistory(), routes })

const mountForm = (router: Router, username: string) =>
	mount(ProfileEditForm, {
		props: { username: USERNAME, profile: profileResource },
		global: {
			plugins: [router],
			provide: {
				$user: { data: { name: 'john@example.com', username } },
			},
			stubs: { teleport: true },
			mocks: { __: (text: string) => text },
		},
	})

// The form's own set_value resource: `makeParams` is what a save would post.
const saveResource = () => {
	const index = createResourceMock.mock.calls.findIndex(
		([options]) => options.url === 'frappe.client.set_value',
	)
	return {
		makeParams: createResourceMock.mock.calls[index][0].makeParams,
		submit: createResourceMock.mock.results[index].value.submit,
	}
}

// The route components are lazy imports, so a navigation started by a close
// resolves a real module load — flushPromises only drains microtasks and would
// return while the navigation is still pending. Wait for the router instead.
const nextNavigation = (router: Router): Promise<void> =>
	new Promise((resolve) => {
		const off = router.afterEach(() => {
			off()
			resolve()
		})
	})

enableAutoUnmount(afterEach)

describe('the profile edit route', () => {
	beforeEach(() => {
		Object.defineProperty(window, 'innerWidth', {
			value: 1024,
			writable: true,
			configurable: true,
		})
		// get_profile_details is a bare frappe.db.get_value, so a field the user
		// never filled in arrives as null, not ''. `headline: ''` is the third
		// case: what a field holds after one save through this form.
		profileResource.data = {
			name: 'john@example.com',
			username: USERNAME,
			first_name: 'John',
			last_name: 'Doe',
			user_image: '/files/john.png',
			headline: '',
			bio: null,
			language: 'en',
			open_to: '',
			linkedin: null,
			github: null,
			twitter: null,
		}
		profileResource.reload.mockClear()
		createResourceMock.mockClear()
		vi.mocked(toast.error).mockClear()
	})

	// The Edit Profile button's `isSessionUser()` gate cannot guard a URL, so
	// somebody else's /user/X/edit has to be refused by the page itself.
	it('refuses the form to anyone but the profile owner', async () => {
		const router = makeRouter()
		await router.push(`/user/${USERNAME}/edit`)
		const wrapper = mountForm(router, 'someoneelse')
		await flushPromises()

		expect(wrapper.find('[data-testid="profile-fields"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="profile-save"]').exists()).toBe(false)
		expect(vi.mocked(toast.warning)).toHaveBeenLastCalledWith(
			expect.stringContaining('You can only edit your own profile.'),
		)
	})

	it('shows the fields to the profile owner', async () => {
		const router = makeRouter()
		await router.push(`/user/${USERNAME}/edit`)
		const wrapper = mountForm(router, USERNAME)
		await flushPromises()

		expect(wrapper.find('[data-testid="profile-fields"]').exists()).toBe(true)
		expect(wrapper.find('[data-testid="profile-save"]').exists()).toBe(true)
	})

	// Cold deep link: nothing opened this form, so there is no history entry of
	// ours to pop and no in-memory profile handed over from a click. The form
	// seeds itself from the resource the parent route already owns — the modal's
	// seeding watcher had no `immediate`, which on this path left it blank.
	it('stands up on a cold deep link and closes onto the profile', async () => {
		const router = makeRouter()
		await router.push(`/user/${USERNAME}/edit`)
		const wrapper = mountForm(router, USERNAME)
		await flushPromises()

		const fields = wrapper.get('[data-testid="profile-fields"]')
		expect(fields.findAll('input').map((input) => input.element.value)).toEqual(
			expect.arrayContaining(['John', 'Doe']),
		)

		const navigated = nextNavigation(router)
		wrapper.findComponent({ name: 'Dialog' }).vm.$emit('update:open', false)
		await navigated
		await flushPromises()
		expect(router.currentRoute.value.name).toBe('ProfileAbout')
		expect(router.currentRoute.value.params.username).toBe(USERNAME)
	})

	// The tab strip drives the child route off `activeTab`, and `edit` matches no
	// tab segment — so without the guard the profile page pushes the About tab
	// over the form the moment it mounts, and the deep link above never renders.
	it('does not let the profile page bounce the form back to a tab', async () => {
		const router = makeRouter()
		await router.push(`/user/${USERNAME}/edit`)
		mount(Profile, {
			props: { username: USERNAME },
			shallow: true,
			global: {
				plugins: [router],
				provide: { $user: { data: { name: 'john@example.com' } } },
				mocks: { __: (text: string) => text },
			},
		})
		await flushPromises()

		expect(router.currentRoute.value.name).toBe('ProfileEditForm')
	})

	it('resumes syncing the tab once the form is left', async () => {
		const router = makeRouter()
		await router.push(`/user/${USERNAME}/edit`)
		mount(Profile, {
			props: { username: USERNAME },
			shallow: true,
			global: {
				plugins: [router],
				provide: { $user: { data: { name: 'john@example.com' } } },
				mocks: { __: (text: string) => text },
			},
		})
		await flushPromises()

		await router.replace(`/user/${USERNAME}/certificates`)
		await flushPromises()

		expect(router.currentRoute.value.name).toBe('ProfileAbout')
	})

	// '' is the only empty the field's options accept, in object form because
	// Select drops a falsy option and the blank row would vanish with it.
	it('offers the Open to blank as the value the field allows', async () => {
		const router = makeRouter()
		await router.push(`/user/${USERNAME}/edit`)
		const wrapper = mountForm(router, USERNAME)
		await flushPromises()

		const openTo = wrapper
			.findAllComponents({ name: 'FormControl' })
			.find((control) => control.props('label') === 'Open to')

		expect(openTo?.props('options')).toEqual([
			{ label: '', value: '' },
			{ label: 'Work', value: 'Work' },
			{ label: 'Hiring', value: 'Hiring' },
		])
	})

	// The blank is only worth offering if choosing it lands back where the field
	// started. Read off the option rather than written as '' so the value the row
	// carries and the value the dirty-check accepts cannot drift apart. Driven
	// through the control's v-model, not an input event: a select has no keystroke.
	it('returns to pristine when Open to goes back to blank', async () => {
		const router = makeRouter()
		await router.push(`/user/${USERNAME}/edit`)
		const wrapper = mountForm(router, USERNAME)
		await flushPromises()

		const openTo = wrapper
			.findAllComponents({ name: 'FormControl' })
			.find((control) => control.props('label') === 'Open to')

		await openTo?.setValue('Work')
		expect(wrapper.text()).toContain('Not Saved')

		const blank = (openTo?.props('options') as { value: string }[])[0].value
		await openTo?.setValue(blank)
		await flushPromises()
		expect(wrapper.text()).not.toContain('Not Saved')
	})

	// An unfilled field arrives as null, an input can only return '', so clearing
	// one used to latch "Not Saved" with no way off it but saving.
	it('stays pristine when a null-backed field is cleared', async () => {
		const router = makeRouter()
		await router.push(`/user/${USERNAME}/edit`)
		const wrapper = mountForm(router, USERNAME)
		await flushPromises()

		const linkedin = wrapper.find('input[data-label="LinkedIn ID"]')
		await linkedin.setValue('a')
		expect(wrapper.text()).toContain('Not Saved')

		await linkedin.setValue('')
		await flushPromises()
		expect(wrapper.text()).not.toContain('Not Saved')
	})

	// The server strips a mandatory value before checking it, so spaces got past
	// the form only to come back as its raw "Value missing" error.
	it('refuses a first name of only spaces before posting it', async () => {
		const router = makeRouter()
		await router.push(`/user/${USERNAME}/edit`)
		const wrapper = mountForm(router, USERNAME)
		await flushPromises()

		await wrapper.find('input[data-label="First Name"]').setValue('   ')
		await wrapper.get('[data-testid="profile-save"]').trigger('click')

		expect(saveResource().submit).not.toHaveBeenCalled()
		expect(toast.error).toHaveBeenCalledWith(
			'Please fill the mandatory fields: First Name',
		)
	})

	// The editor sends an emptied document as `<p></p>`, never '', so typing
	// into an empty Bio and deleting it again left "Not Saved" on.
	it('stays pristine when the Bio is typed into and emptied again', async () => {
		const router = makeRouter()
		await router.push(`/user/${USERNAME}/edit`)
		const wrapper = mountForm(router, USERNAME)
		await flushPromises()

		const bio = wrapper.findComponent({ name: 'RichTextEditor' })
		bio.vm.$emit('change', '<p>a</p>')
		await flushPromises()
		expect(wrapper.text()).toContain('Not Saved')

		bio.vm.$emit('change', '<p></p>')
		await flushPromises()
		expect(wrapper.text()).not.toContain('Not Saved')
	})

	// Saved as markup, an emptied Bio counts as filled in: the About tab shows a
	// blank block instead of "No introduction".
	it('saves an emptied Bio as empty, not as editor markup', async () => {
		profileResource.data!.bio = '<p>Old bio</p>'
		const router = makeRouter()
		await router.push(`/user/${USERNAME}/edit`)
		const wrapper = mountForm(router, USERNAME)
		await flushPromises()

		wrapper
			.findComponent({ name: 'RichTextEditor' })
			.vm.$emit('change', '<p></p>')
		await flushPromises()
		await wrapper.get('[data-testid="profile-save"]').trigger('click')

		const { makeParams, submit } = saveResource()
		expect(submit).toHaveBeenCalledOnce()
		expect(makeParams().fieldname.bio).toBe('')
	})
})
