<template>
	<Sidebar
		:collapsed="sidebarStore.isSidebarCollapsed"
		width="14rem"
		:ariaLabel="__('Main')"
		class="border-e"
		@update:collapsed="setCollapsed"
	>
		<UserDropdown />
		<ScrollArea class="min-h-0 flex-1" viewportClass="px-2 pt-2">
			<div v-if="sidebarSettings.data" class="flex flex-col gap-0.5">
				<template v-for="row in sidebarRows" :key="row.key">
					<div v-if="row.kind === 'gap'" class="h-2.5" aria-hidden="true" />
					<SidebarSection
						v-else-if="row.kind === 'accordion'"
						:label="__(row.label)"
						collapsible
						:collapsed="!sidebarStore.isGroupOpen(row.key)"
						@update:collapsed="sidebarStore.toggleGroup(row.key)"
					>
						<SidebarLink
							v-for="item in row.items"
							:key="item.key"
							:link="item.link"
						/>
					</SidebarSection>
					<SidebarLink v-else :link="row.link" />
				</template>
			</div>
		</ScrollArea>
		<div class="mt-auto flex flex-col gap-1 px-2 pb-2">
			<div
				v-if="readOnlyMode && !sidebarStore.isSidebarCollapsed"
				class="z-10 m-2 bg-surface-elevation-2 py-2.5 px-3 text-p-xs text-ink-gray-7 rounded-5"
			>
				{{ readOnlyNotice }}
			</div>
			<template v-if="!isLoggedIn">
				<SidebarItem
					v-if="sidebarStore.isSidebarCollapsed"
					:label="__('Log in')"
					icon="lucide-log-in"
					:active="false"
					:onClick="() => redirectToLogin()"
				/>
				<SidebarCard
					v-else
					data-testid="sidebar-log-in"
					:title="__('Log in')"
					:description="
						__('Log in or sign up to enroll and keep track of your progress.')
					"
					icon="lucide-log-in"
					:action="{
						label: __('Log in'),
						variant: 'solid',
						onClick: () => redirectToLogin(),
					}"
				/>
			</template>
			<template v-if="isStudent && !profileIsComplete">
				<SidebarItem
					v-if="sidebarStore.isSidebarCollapsed"
					:label="__('Complete your profile')"
					icon="lucide-user"
					:route="profileRoute"
					:active="false"
				/>
				<SidebarCard
					v-else
					:title="__('Complete your profile')"
					:description="
						__('Highlight what makes you unique and show your skills.')
					"
					icon="lucide-user"
<<<<<<< HEAD
					:action="{
						label: __('My Profile'),
						route: profileRoute,
						iconLeft: 'lucide-chevrons-right',
					}"
				/>
=======
				>
					<template #title>
						<span class="block pe-7">{{ __('Fill in your profile') }}</span>
						<div class="absolute end-1.5 top-1.5">
							<Dropdown
								:options="[
									{
										label: __('Hide for now'),
										icon: 'lucide-eye-off',
										onClick: closeProfileNudge,
									},
									{
										label: __('Don\'t show again'),
										icon: 'lucide-bell-off',
										onClick: hideProfileNudgeForGood,
									},
								]"
								side="right"
							>
								<Button
									variant="ghost"
									size="xs"
									icon="lucide-x"
									:aria-label="__('Close')"
								/>
							</Dropdown>
						</div>
					</template>
					<template #description>
						{{
							__('A photo, a headline and a short bio help people know you.')
						}}
					</template>
					<template #actions>
						<div class="flex flex-col gap-3">
							<div class="flex items-center gap-2">
								<div class="flex flex-1 gap-1" aria-hidden="true">
									<!-- Filled from the left by how many are done, whichever they are. -->
									<span
										v-for="index in profileSteps.length"
										:key="index"
										class="h-1 flex-1 rounded-full"
										:class="
											index <= profileStepsDone
												? 'bg-surface-gray-7'
												: 'bg-surface-gray-3'
										"
									/>
								</div>
								<span class="text-p-xs text-ink-gray-6">
									{{
										__('{0} of {1}').format(
											profileStepsDone,
											profileSteps.length
										)
									}}
								</span>
							</div>
							<Button
								class="w-full"
								variant="subtle"
								size="sm"
								:label="__('Finish my profile')"
								:route="profileRoute"
							/>
						</div>
					</template>
				</SidebarCard>
>>>>>>> 814e825 (fix(profile): fill the profile card's bars from the left)
			</template>
			<TrialBanner
				v-if="isV1CloudAdmin()"
				:isSidebarCollapsed="sidebarStore.isSidebarCollapsed"
				:afterUpgrade="() => capture('upgrade_plan_from_trial_banner')"
			/>
			<TrialCard :collapsed="sidebarStore.isSidebarCollapsed" />
			<GettingStartedBanner
				v-if="showOnboarding && !isOnboardingStepsCompleted"
				:isSidebarCollapsed="sidebarStore.isSidebarCollapsed"
				appName="learning"
			/>
			<div
				v-if="readOnlyMode && sidebarStore.isSidebarCollapsed"
				class="mt-4 flex ps-2"
			>
				<Tooltip>
					<span
						class="lucide-circle-alert size-4 text-ink-gray-7 cursor-pointer"
						aria-hidden="true"
					/>
					<template #content>
						<div class="max-w-[30ch] text-center text-p-xs">
							{{ readOnlyNotice }}
						</div>
					</template>
				</Tooltip>
				<span class="sr-only">{{ readOnlyNotice }}</span>
			</div>
			<SidebarItem
				v-if="showOnboarding"
				class="mt-2"
				:label="__('Help')"
				icon="lucide-circle-help"
				:active="false"
				:onClick="toggleHelp"
			/>
			<SidebarItem
				v-if="canSendFeedback"
				:label="__('Feedback')"
				icon="lucide-message-square"
				:active="false"
				:onClick="() => (showFeedbackModal = true)"
			/>
			<SidebarCollapseButton class="mt-1" />
		</div>
		<!-- Fades in, so landing from setup does not end on a panel popping up. -->
		<Transition
			appear
			enter-active-class="transition-opacity duration-500 ease-out motion-reduce:transition-none"
			enter-from-class="opacity-0"
			leave-active-class="transition-opacity duration-150 ease-in motion-reduce:transition-none"
			leave-to-class="opacity-0"
		>
			<HelpModal
				class="getting-started"
				data-testid="onboarding-help-modal"
				v-if="showOnboarding && showHelpModal"
				v-model="showHelpModal"
				v-model:articles="articles"
				appName="learning"
				title="Frappe Learning"
				:logo="LMSLogo"
				:afterSkip="(step) => capture('onboarding_step_skipped_' + step)"
				:afterSkipAll="() => capture('onboarding_steps_skipped')"
				:afterReset="(step) => capture('onboarding_step_reset_' + step)"
				:afterResetAll="() => capture('onboarding_steps_reset')"
				docsLink="https://docs.frappe.io/learning"
			/>
		</Transition>
		<IntermediateStepModal
			v-model="showIntermediateModal"
			:currentStep="currentStep"
		/>
		<TrialFeedbackModal
			v-if="showFeedbackModal"
			v-model="showFeedbackModal"
			:content="trialFeedbackContent()"
		/>
	</Sidebar>
	<CommandPalette v-model="settingsStore.isCommandPaletteOpen" />
</template>

<script setup>
import { getSidebarLinks } from '@/utils'
import { usersStore } from '@/stores/user'
import { storeToRefs } from 'pinia'
import { sessionStore } from '@/stores/session'
import { seesOnboarding } from '@/utils/onboarding'
import { redirectToLogin } from '@/utils/login'
import { useSidebar } from '@/stores/sidebar'
import { useSettings } from '@/stores/settings'
import {
	call,
	ScrollArea,
	Sidebar,
	SidebarCard,
	SidebarItem,
	SidebarSection,
	Tooltip,
} from 'frappe-ui'
import { buildSidebarRows } from '@/utils/sidebarRows'
import LMSLogo from '@/components/Icons/LMSLogo.vue'
import { useRouter } from 'vue-router'
import {
	ref,
	onMounted,
	inject,
	watch,
	reactive,
	markRaw,
	h,
	onUnmounted,
	computed,
} from 'vue'
import { BookOpen, FileText, Globe, Users } from 'lucide-vue-next'
import { TrialBanner } from '@framework/ui/components/TrialBanner/index'
import {
	HelpModal,
	GettingStartedBanner,
	useOnboarding,
	showHelpModal,
	minimize,
	IntermediateStepModal,
} from '@framework/ui/components/Onboarding/index'
import { useTelemetry } from '@framework/ui/telemetry/index'
import { setFormSource } from '@/composables/formTracking'
import InviteIcon from '@/components/Icons/InviteIcon.vue'
import UserDropdown from '@/components/Sidebar/UserDropdown.vue'
import TrialCard from '@/components/Sidebar/TrialCard.vue'
import TrialFeedbackModal from '@/components/Modals/TrialFeedbackModal.vue'
import { useCanSendTrialFeedback } from '@/composables/useTrialCard'
import { trialFeedbackContent } from '@/utils/trialFeedback'
import { isV1CloudAdmin } from '@/composables/cloudSettings'
import SidebarLink from '@/components/Sidebar/SidebarLink.vue'
import SidebarCollapseButton from '@/components/Sidebar/SidebarCollapseButton.vue'
import CommandPalette from '@/components/CommandPalette/CommandPalette.vue'
import { pushSettingsHash } from '@/composables/useSettingsHash'
import {
	loadUnreadCount,
	unreadCount,
	unreadNotifications,
} from '@/stores/notifications'

const { userResource } = usersStore()
let sidebarStore = useSidebar()
const socket = inject('$socket')
const sidebarLinks = ref(null)
const { capture } = useTelemetry()
const canSendFeedback = useCanSendTrialFeedback()
const showFeedbackModal = ref(false)
const isInstructor = ref(false)
const { sidebarSettings, programs, loadSidebarSettings } = useSettings()
const settingsStore = useSettings()
const showOnboarding = ref(false)
const showIntermediateModal = ref(false)
const currentStep = ref({})
const router = useRouter()
let onboardingDetails
let isOnboardingStepsCompleted = false
const readOnlyMode = window.read_only_mode
const readOnlyNotice = __(
	'This site is being updated. You will not be able to make any changes. Full access will be restored shortly.'
)
const openCourseForm = () => {
	setFormSource('onboarding')
	router.push({ name: 'NewCourse' })
}

// Opens the help panel, or brings it back when it was minimized.
const toggleHelp = () => {
	showHelpModal.value = minimize.value ? true : !showHelpModal.value
	minimize.value = !showHelpModal.value
	if (showHelpModal.value) {
		capture('onboarding_help_opened', {
			role: userResource.data?.is_system_manager
				? 'system_manager'
				: 'moderator',
		})
	}
}
const iconProps = {
	strokeWidth: 1.5,
	width: 16,
	height: 16,
}

onMounted(() => {
	setUpOnboarding()
	addKeyboardShortcut()
	updateSidebarLinks()
	loadUnreadCount()
	socket.on('publish_lms_notifications', () => {
		unreadNotifications.reload()
	})
})

// The count lives in stores/notifications now, so the badge follows it rather
// than being written from the resource's onSuccess.
watch(unreadCount, () => updateUnreadCount())

const sidebarRows = computed(() =>
	buildSidebarRows(sidebarLinks.value ?? [], sidebarSettings.data)
)

const onKeyboardShortcut = (e) => {
	if (
		e.key === 'k' &&
		(e.ctrlKey || e.metaKey) &&
		!e.repeat &&
		!e.target.classList.contains('ProseMirror')
	) {
		toggleCommandPalette()
		e.preventDefault()
	}
}

const addKeyboardShortcut = () => {
	window.addEventListener('keydown', onKeyboardShortcut)
}

const toggleCommandPalette = () => {
	settingsStore.isCommandPaletteOpen = !settingsStore.isCommandPaletteOpen
}

const updateUnreadCount = () => {
	sidebarLinks.value?.forEach((link) => {
		link.items.forEach((item) => {
			if (item.label === 'Notifications') {
				item.count = unreadCount.value || 0
			}
		})
	})
}

const setCollapsed = (collapsed) => {
	sidebarStore.isSidebarCollapsed = collapsed
	localStorage.setItem('isSidebarCollapsed', JSON.stringify(collapsed))
}

const getFirstCourse = async () => {
	let firstCourse = localStorage.getItem('firstCourse')
	if (firstCourse) return firstCourse
	return await call('lms.lms.onboarding.get_first_course')
}

// Five steps, in the order of the goal picked in setup: a course first for most,
// a batch first for someone bringing their learners in.
const allSteps = [
	{
		name: 'create_first_course',
		title: __('Create your first course'),
		icon: markRaw(h(BookOpen, iconProps)),
		completed: false,
		onClick: () => {
			minimize.value = true
			// Opens the form itself: sent to the course list instead, nothing
			// happened when the list was already open.
			openCourseForm()
		},
	},
	{
		name: 'create_first_lesson',
		title: __('Add your first lesson'),
		icon: markRaw(h(FileText, iconProps)),
		completed: false,
		dependsOn: 'create_first_course',
		onClick: async () => {
			minimize.value = true
			let course = await getFirstCourse()
			if (course) {
				router.push({
					name: 'CourseDetail',
					params: { courseName: course },
					hash: '#editor',
				})
			} else {
				openCourseForm()
			}
		},
	},
	{
		name: 'publish_first_course',
		title: __('Publish your course'),
		icon: markRaw(h(Globe, iconProps)),
		completed: false,
		dependsOn: 'create_first_lesson',
		onClick: async () => {
			minimize.value = true
			let course = await getFirstCourse()
			if (course) {
				router.push({ name: 'CourseDetail', params: { courseName: course } })
			} else {
				openCourseForm()
			}
		},
	},
	{
		name: 'invite_students',
		title: __('Invite your team and students'),
		icon: markRaw(h(InviteIcon, iconProps)),
		completed: false,
		onClick: () => {
			minimize.value = true
			pushSettingsHash(router, 'members')
		},
	},
	{
		name: 'create_first_batch',
		title: __('Create your first batch'),
		icon: markRaw(h(Users, iconProps)),
		completed: false,
		onClick: () => {
			minimize.value = true
			setFormSource('onboarding')
			router.push({ name: 'NewBatch' })
		},
	},
].map((step) => reactive(step))

const BATCH_FIRST = [
	'create_first_batch',
	'invite_students',
	'create_first_course',
	'create_first_lesson',
	'publish_first_course',
]

const stepsFor = (goal) => {
	if (goal !== 'Onboard my existing learners') return allSteps
	return BATCH_FIRST.map((name) => allSteps.find((step) => step.name === name))
}

// The goal from this browser, else from the server, asked twice so one failed
// request does not put the checklist in the wrong order for the visit.
const firstGoal = async () => {
	const saved = localStorage.getItem('lmsFirstGoal')
	if (saved) return saved
	for (const delay of [0, 2000]) {
		if (delay) await new Promise((resolve) => setTimeout(resolve, delay))
		try {
			const goal = (await call('lms.lms.onboarding.get_setup_state'))
				?.first_goal
			if (goal) localStorage.setItem('lmsFirstGoal', goal)
			return goal
		} catch {
			// Try once more.
		}
	}
	return null
}

const articles = ref([
	{
		title: __('Introduction'),
		opened: false,
		subArticles: [
			{ name: 'introduction', title: __('Introduction') },
			{ name: 'setting-up', title: __('Setting up') },
		],
	},
	{
		title: __('Creating a course'),
		opened: false,
		subArticles: [
			{ name: 'create-a-course', title: __('Create a course') },
			{ name: 'add-a-chapter', title: __('Add a chapter') },
			{
				name: 'course-creation/adding-a-lesson/adding-simple-content',
				title: __('Add a lesson'),
			},
		],
	},
	{
		title: __('Creating a batch'),
		opened: false,
		subArticles: [
			{ name: 'create-a-batch', title: __('Create a batch') },
			{ name: 'create-a-live-class', title: __('Create a live class') },
		],
	},
	{
		title: __('Learning Paths'),
		opened: false,
		subArticles: [{ name: 'add-a-program', title: __('Add a program') }],
	},
	{
		title: __('Assessments'),
		opened: false,
		subArticles: [
			{ name: 'quizzes', title: __('Quizzes') },
			{ name: 'assignments', title: __('Assignments') },
		],
	},
	{
		title: __('Certification'),
		opened: false,
		subArticles: [
			{ name: 'issue-a-certificate', title: __('Issue a Certificate') },
			{
				name: 'custom-certificate-templates',
				title: __('Custom Certificate Templates'),
			},
		],
	},
	{
		title: __('Monetization'),
		opened: false,
		subArticles: [
			{
				name: 'setting-up-payment-gateway',
				title: __('Setting up payment gateway'),
			},
		],
	},
	{
		title: __('Settings'),
		opened: false,
		subArticles: [{ name: 'roles', title: __('Roles') }],
	},
])

const setUpOnboarding = async () => {
	if (seesOnboarding(userResource.data)) {
		onboardingDetails = useOnboarding('learning')
		const goal = onboardingDetails.isOnboardingStepsCompleted.value
			? null
			: await firstGoal()
		onboardingDetails.setUp(stepsFor(goal))
		isOnboardingStepsCompleted = onboardingDetails.isOnboardingStepsCompleted
		showOnboarding.value = true
	}
}

watch(userResource, async () => {
	await userResource.promise
	if (userResource.data) {
		isInstructor.value = userResource.data.is_instructor
		await programs.reload()
		setUpOnboarding()
	}
	updateSidebarLinks()
})

watch(settingsStore.settings, () => {
	updateSidebarLinks()
})

watch(
	() => sidebarSettings.data,
	() => updateSidebarLinks(),
	{ deep: true }
)

const updateSidebarLinks = () => {
	sidebarLinks.value = getSidebarLinks()
	loadSidebarSettings()
	updateUnreadCount()
}

const isStudent = computed(() => {
	return userResource.data?.is_student
})

const { isLoggedIn } = storeToRefs(sessionStore())

const profileRoute = computed(() => ({
	name: 'Profile',
	params: { username: userResource.data?.username },
}))

<<<<<<< HEAD
=======
// Closing the card hides it until the next login; "Don't show this again" is
// saved for the user. The login is told apart by its time.
const profileNudgeKey = computed(
	() => `profileNudgeClosed:${userResource.data?.name}`
)
const closedForLogin = ref(false)
const readClosedLogin = () => {
	try {
		return localStorage.getItem(profileNudgeKey.value)
	} catch {
		return null
	}
}
const profileNudgeHidden = computed(
	() =>
		Boolean(userResource.data?.hide_profile_nudge) ||
		closedForLogin.value ||
		(Boolean(userResource.data?.last_login) &&
			readClosedLogin() === String(userResource.data?.last_login))
)
const closeProfileNudge = () => {
	closedForLogin.value = true
	try {
		localStorage.setItem(
			profileNudgeKey.value,
			String(userResource.data?.last_login || '')
		)
	} catch {
		// Without storage the card still hides for this visit.
	}
}
const hideProfileNudgeForGood = () => {
	closedForLogin.value = true
	call('lms.lms.api.hide_profile_nudge').then(() => {
		if (userResource.data) userResource.data.hide_profile_nudge = 1
	})
}

const profileSteps = computed(() => [
	Boolean(userResource.data?.user_image),
	Boolean(userResource.data?.headline),
	Boolean(userResource.data?.bio),
])
const profileStepsDone = computed(
	() => profileSteps.value.filter(Boolean).length
)

>>>>>>> 814e825 (fix(profile): fill the profile card's bars from the left)
const profileIsComplete = computed(() => {
	return (
		userResource.data?.user_image &&
		userResource.data?.headline &&
		userResource.data?.bio
	)
})

onUnmounted(() => {
	socket.off('publish_lms_notifications')
	window.removeEventListener('keydown', onKeyboardShortcut)
})
</script>

<style scoped>
.getting-started :deep(.overflow-y-auto) {
	scrollbar-width: thin;
	scrollbar-color: var(--outline-gray-3) transparent;
}
</style>
