<template>
	<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
	<NoPermission v-if="!$user.data" />
	<div v-else-if="profile.data">
		<PageHeader :breadcrumbs="breadcrumbs">
			<template #actions>
				<HeaderButton
					v-if="isSessionUser()"
					variant="ghost"
					:label="__('Refresh session')"
					icon="lucide-refresh-ccw"
					:loading="isRefreshingSession"
					@click="reloadUser()"
				/>
			</template>
		</PageHeader>
		<ProfileCover
			:cover-image="profile.data.cover_image"
			:is-session-user="isSessionUser()"
			:read-only="readOnlyMode"
			@select="setCoverImage"
		/>
		<div class="mx-auto -mt-10 max-w-4xl px-5">
			<!-- Only the avatar overlaps the cover: the name starts below it. -->
			<div class="flex flex-col items-center @2xl:flex-row @2xl:items-start">
				<div>
					<ProfileAvatar
						:image="profile.data.user_image"
						:full-name="profile.data.full_name"
						:open-to="profile.data.open_to"
					/>
				</div>
				<div
					class="mt-5 min-w-0 text-center @2xl:mt-12 @2xl:ms-6 @2xl:text-start"
				>
					<h1 class="text-4xl-semibold text-ink-gray-9">
						{{ profile.data.full_name }}
					</h1>
					<div
						v-if="profile.data.headline"
						class="mt-1 text-p-base text-ink-gray-7"
					>
						{{ profile.data.headline }}
					</div>
					<ProfileSocialLinks
						v-if="
							profile.data.twitter ||
							profile.data.linkedin ||
							profile.data.github
						"
						:twitter="profile.data.twitter"
						:linkedin="profile.data.linkedin"
						:github="profile.data.github"
					/>
				</div>
				<div
					v-if="isSessionUser() && !readOnlyMode"
					class="mt-3 flex shrink-0 items-center gap-2 @2xl:mt-12 @2xl:ms-auto"
				>
					<Button @click="editProfile()">
						<template #prefix>
							<span class="lucide-edit size-4 text-ink-gray-7" />
						</template>
						{{ __('Edit Profile') }}
					</Button>
					<Button @click="showPasswordDialog = true">
						<template #prefix>
							<span class="lucide-key-round size-4 text-ink-gray-7" />
						</template>
						{{ __('Change password') }}
					</Button>
				</div>
			</div>

			<div class="mb-4 mt-10">
				<TabButtons
					:fluid="isMobile"
					:options="getTabButtons()"
					v-model="activeTab"
				/>
			</div>
			<SkeletonLoader
				v-if="awaitingEmail"
				:lines="4"
				class="mb-10 mt-7"
				data-testid="profile-tab-skeleton"
			/>
			<router-view
				v-else-if="!onBlockedTab"
				:profile="profile"
				:key="profile.data.username"
			/>
		</div>
		<ChangePasswordDialog
			v-if="isSessionUser()"
			v-model:open="showPasswordDialog"
		/>
	</div>
	<NotFound v-else-if="profile.fetched || profile.error" />
	<div v-else aria-hidden="true">
		<SkeletonLoader variant="header" />
		<div class="h-[130px] bg-surface-gray-2 motion-safe:animate-pulse" />
		<SkeletonLoader :lines="6" class="mx-auto max-w-4xl p-5" />
	</div>
</template>
<script setup>
import { Button, TabButtons, toast, usePageMeta } from 'frappe-ui'
import {
	computed,
	inject,
	watch,
	reactive,
	ref,
	onMounted,
	watchEffect,
} from 'vue'
import {
	useFrappe,
	useFrappeGetCall,
	useFrappePostCall,
	useFrappeMutation,
} from '@/data'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import { sessionStore } from '@/stores/session'
import { useRoute, useRouter } from 'vue-router'
import { convertToTitleCase } from '@/utils'
import { useScreenSize } from '@/utils/composables'
import UserAvatar from '@/components/UserAvatar.vue'
import NoPermission from '@/components/NoPermission.vue'
import NotFound from '@/pages/NotFound.vue'
import ProfileAvatar from '@/components/Profile/ProfileAvatar.vue'
import ProfileCover from '@/components/Profile/ProfileCover.vue'
import ProfileSocialLinks from '@/components/Profile/ProfileSocialLinks.vue'
import ChangePasswordDialog from '@/components/Profile/ChangePasswordDialog.vue'
import SkeletonLoader from '@/components/SkeletonLoader.vue'
import { useLoadingAnnouncement } from '@/utils/a11y'
import { openFormRoute } from '@/composables/useFormRoute'

const { user, brand } = sessionStore()
const $user = inject('$user')
const route = useRoute()
const router = useRouter()
const activeTab = ref('')
const showPasswordDialog = ref(false)
const readOnlyMode = window.read_only_mode
const { isMobile } = useScreenSize()

const props = defineProps({
	username: {
		type: String,
		required: true,
	},
})

onMounted(() => setActiveTab())

const { call } = useFrappe()

// A guest is shown NoPermission and never asks.
const profileCall = useFrappeGetCall(
	() => ($user.data ? 'lms.lms.profile.get_profile_details' : null),
	() => ({ username: props.username })
)

// get_profile_details sends another user's email to no one. The moderator-only
// tabs (Roles, Slots, Schedule) act on it, so a moderator reads it from User
// under their own DocPerms, and the tabs wait for it.
const resolvedEmail = ref(null)

const withResolvedEmail = (data) => {
	if (data && !data.name && resolvedEmail.value?.username === data.username)
		return { ...data, name: resolvedEmail.value.name }
	return data
}

// The tabs, ProfileRoles among them, read this as `{ data, reload }`.
const profile = reactive({
	data: computed(() => withResolvedEmail(profileCall.data.value?.message)),
	fetched: computed(() => profileCall.data.value !== undefined),
	error: profileCall.error,
	reload: () => profileCall.mutate(),
})

// A lookup can outlive a navigation to another profile, so each response is
// bound to the username it asked about and dropped once that profile is gone.
const settleEmail = (username, name) => {
	if (username !== profile.data?.username) return
	resolvedEmail.value = { username, name }
}

const loadingAnnouncement = useLoadingAnnouncement(
	() => !profile.data && !profile.error,
	() => (profile.data ? __('Profile loaded') : '')
)

const awaitingEmail = computed(
	() =>
		Boolean($user.data?.can_manage_members) &&
		Boolean(profile.data) &&
		!profile.data.name &&
		resolvedEmail.value?.username !== profile.data.username
)

watch(
	() => awaitingEmail.value && profile.data?.username,
	(username) => {
		if (!username) return
		call
			.post('frappe.client.get_value', {
				doctype: 'User',
				filters: { username },
				fieldname: 'name',
			})
			.then(({ message }) => settleEmail(username, message?.name || null))
			.catch(() => settleEmail(username, null))
	},
	{ immediate: true }
)

const { call: setValue } = useFrappePostCall('frappe.client.set_value')

const setValueMutation = useFrappeMutation({ run: setValue })

const setCoverImage = (url) =>
	setValueMutation.run(
		{
			doctype: 'User',
			name: profile.data?.name,
			fieldname: 'cover_image',
			value: url,
		},
		{ onSuccess: () => profile.reload() }
	)

const setActiveTab = () => {
	let fragments = route.path.split('/')
	let sections = ['certificates', 'roles', 'slots', 'schedule']
	sections.forEach((section) => {
		if (fragments.includes(section)) {
			activeTab.value = convertToTitleCase(section)
		}
	})
	if (!activeTab.value || onBlockedTab.value) activeTab.value = 'About'
}

const TAB_ROUTES = {
	About: 'ProfileAbout',
	Certificates: 'ProfileCertificates',
	Roles: 'ProfileRoles',
	Slots: 'ProfileEvaluator',
	Schedule: 'ProfileEvaluationSchedule',
}

// The edit form is a child route, not a tab, and `edit` matches none of the tab
// segments — so setActiveTab lands on About and this effect would push the About
// tab straight over a deep link to the form before it ever renders.
watchEffect(() => {
	if (!activeTab.value || route.name === 'ProfileEditForm') return
	const routeName = TAB_ROUTES[activeTab.value]
	const target = routeName && { name: routeName }
	// `route.name` is read through the router's current-route ref, so this effect
	// re-runs on every navigation, a hash-only one included, and a bare {name}
	// push carries no hash. That took '#settings/<slug>' straight back off the
	// URL, so settings never opened on this page.
	if (!target || route.name === target.name) return
	if (onBlockedTab.value) router.replace(target)
	else router.push(target)
})

const editProfile = () => {
	openFormRoute(router, {
		name: 'ProfileEditForm',
		params: { username: props.username },
	})
}

const isSessionUser = () => {
	return (
		Boolean(profile.data?.username) &&
		$user.data?.username === profile.data?.username
	)
}

// Another evaluator's slots and schedule are keyed on their email, which only a
// moderator is sent; the endpoints refuse anyone else anyway.
const canSeeEvaluatorTabs = () => {
	if ($user.data?.can_manage_members) return true
	return $user.data?.can_set_availability && isSessionUser()
}

// Only an LMS Evaluator can be picked as a course or batch evaluator, so only
// their profile has availability. Moderator alone lets you edit it, not have it.
const profileCanEvaluate = () => {
	return Boolean(profile.data?.roles?.includes('LMS Evaluator'))
}

const showEvaluatorTabs = () => canSeeEvaluatorTabs() && profileCanEvaluate()

const getTabButtons = () => {
	let buttons = [
		{ label: __('About'), value: 'About' },
		{ label: __('Certificates'), value: 'Certificates' },
	]
	if ($user.data?.can_manage_members) {
		buttons.push({ label: __('Roles'), value: 'Roles' })
	}

	if (showEvaluatorTabs()) {
		buttons.push({ label: __('Slots'), value: 'Slots' })
		buttons.push({ label: __('Schedule'), value: 'Schedule' })
	}
	return buttons
}

// A tab route is blocked when the viewer's tab strip does not offer that tab.
const isTabBlocked = (name) => {
	const tab = Object.keys(TAB_ROUTES).find((key) => TAB_ROUTES[key] === name)
	return Boolean(tab) && !getTabButtons().some((button) => button.value === tab)
}

// A deep link to /roles, /slots or /schedule is sent to About once the profile
// it names is known and can't show that tab.
const onBlockedTab = computed(
	() => profile.data?.username === props.username && isTabBlocked(route.name)
)

watch(onBlockedTab, (blocked) => {
	if (blocked) activeTab.value = 'About'
})

const { call: clearSession, loading: clearingSession } = useFrappePostCall(
	'frappe.sessions.clear'
)

const isRefreshingSession = computed(
	() => clearingSession.value || $user.isLoading
)

const reportRefreshFailure = (err) => {
	toast.error(__('Failed to refresh session'))
	console.error(err)
}

const clearSessionMutation = useFrappeMutation({ run: clearSession })

const reloadUser = () => {
	if (isRefreshingSession.value) return
	clearSessionMutation.run(undefined, {
		onSuccess() {
			return $user
				.mutate()
				.then(() => {
					profile.reload()
					toast.success(__('Session refreshed successfully'))
				})
				.catch(reportRefreshFailure)
		},
		onError: reportRefreshFailure,
	})
}

const breadcrumbs = computed(() => {
	let crumbs = [
		{
			label: __('People'),
		},
		{
			label: profile.data?.full_name,
			route: {
				name: 'Profile',
				params: {
					username: user.doc?.username,
				},
			},
		},
	]
	return crumbs
})

usePageMeta(() => {
	return {
		title: profile.data?.full_name,
		icon: brand.favicon,
	}
})
</script>
