<template>
	<SetupPreviewLogin
		v-if="step?.type === 'password'"
		:email="email"
		:password-length="passwordLength"
		:ready="passwordReady"
		:email-link="false"
		:labels="loginLabels"
	>
		<template #logo>
			<LMSLogo />
		</template>
	</SetupPreviewLogin>
	<!-- As wide as the window shows, so the header's buttons and the Users dialog stay in
	     view; only the cards run on past its edge. -->
	<div
		v-else
		class="relative flex h-full w-full max-w-[var(--setup-preview-visible)]"
	>
		<Sidebar
			:collapsed="false"
			width="14rem"
			:ariaLabel="__('Preview')"
			class="border-e"
		>
			<div class="py-2">
				<div class="rounded transition-colors" :class="hovered('brand')">
					<SidebarHeader
						:title="brandName.trim() || __('Learning')"
						:subtitle="convertToTitleCase(userName)"
					>
						<template #prefix>
							<img
								v-if="brandLogo"
								:src="safeUrl(brandLogo)"
								alt=""
								class="size-full rounded object-cover"
							/>
							<LMSLogo v-else class="size-full" />
						</template>
					</SidebarHeader>
				</div>
			</div>
			<div class="flex flex-col gap-0.5 px-2 pt-2">
				<!-- First, as Raven puts the channel being set up, with the grey rows after it. -->
				<template v-if="landingLink">
					<SidebarItem
						:label="__(landingLink.label)"
						:icon="iconFor(landingLink.icon)"
						:active="false"
						class="rounded"
						:class="hovered('goal')"
					/>
					<div class="h-2.5" />
				</template>
				<template v-for="(group, index) in links" :key="group.label">
					<div v-if="index" class="h-2.5" />
					<div
						v-for="(link, row) in group.items.filter((l) => l !== landingLink)"
						:key="link.label"
						class="flex h-7 items-center gap-2 px-2 motion-safe:animate-pulse"
					>
						<div class="size-4 rounded-4 bg-surface-gray-3" />
						<div
							class="h-3 rounded-4 bg-surface-gray-3"
							:class="barWidth(row)"
						/>
					</div>
				</template>
			</div>
			<div class="mt-auto flex flex-col gap-1 px-2 pb-2">
				<SidebarCollapseButton />
			</div>
		</Sidebar>
		<div class="flex min-w-0 flex-1 flex-col overflow-hidden">
			<SetupPreviewSwap>
				<div
					:key="view"
					class="flex min-h-0 flex-1 flex-col"
					:class="!handingOver && 'app-columns'"
				>
					<SetupPreviewPage :batches="view === 'Batches'">
						<template
							v-if="step?.name === 'current_tool' && view === 'Courses'"
							#actions
						>
							<SetupPreviewImport :tool="answers.current_tool" />
						</template>
					</SetupPreviewPage>
				</div>
			</SetupPreviewSwap>
		</div>
		<Transition
			enter-active-class="transition-opacity duration-150"
			leave-active-class="transition-opacity duration-150"
			enter-from-class="opacity-0"
			leave-to-class="opacity-0"
		>
			<SetupPreviewMembers
				v-if="step?.type === 'invite' && (inviteTyped || invitees.length)"
				:owner="{ name: convertToTitleCase(userName), email }"
				:invitees="invitees"
			/>
		</Transition>
	</div>
</template>

<script setup>
import { Sidebar, SidebarHeader, SidebarItem } from 'frappe-ui'
import {
	SetupPreviewLogin,
	SetupPreviewSwap,
} from '@framework/ui/components/SetupFlow/index'
import * as icons from '@/utils/lucideIcons'
import { computed } from 'vue'
import { safeUrl } from '@/utils/safeUrl'
import LMSLogo from '@/components/Icons/LMSLogo.vue'
import SetupPreviewImport from '@/components/Setup/SetupPreviewImport.vue'
import SetupPreviewMembers from '@/components/Setup/SetupPreviewMembers.vue'
import SetupPreviewPage from '@/components/Setup/SetupPreviewPage.vue'
import SidebarCollapseButton from '@/components/Sidebar/SidebarCollapseButton.vue'
import { convertToTitleCase, getSidebarLinks } from '@/utils'

/**
 * The app as it is being set up. Its pages stay grey, as they look while they
 * load; answers show in the frame around them. The name and logo, and the page
 * setup opens on, stay once given; the Import menu shows on the tool question and
 * Settings > Users while invites are typed. The part the open step changes looks hovered.
 */
const props = defineProps({
	step: { type: Object, default: null },
	answers: { type: Object, required: true },
	email: { type: String, default: '' },
	/** Under the app name in the sidebar header, as the app shows the signed-in user. */
	userName: { type: String, default: '' },
	passwordLength: { type: Number, default: 0 },
	passwordReady: { type: Boolean, default: false },
	/** The name and logo being typed on the brand step, shown in the sidebar header as they will be. */
	brandName: { type: String, default: '' },
	brandLogo: { type: String, default: '' },
	invitees: { type: Array, default: () => [] },
	/** An email is being typed on the invite step, valid yet or not: Settings > Users opens. */
	inviteTyped: { type: Boolean, default: false },
	/** True while the preview grows into the app, so the page takes the app's own columns. */
	handingOver: { type: Boolean, default: false },
})

const ONBOARD = 'Onboard my existing learners'
// Varied, so the grey rows don't read as a barcode.
const BAR_WIDTHS = ['w-16', 'w-20', 'w-12', 'w-24']

const links = getSidebarLinks()
const goal = computed(() => props.answers.first_milestone)
const view = computed(() => (goal.value === ONBOARD ? 'Batches' : 'Courses'))
// The page setup will open on shows in the sidebar once the goal is chosen.
const landingLink = computed(() =>
	goal.value
		? links
				.flatMap((group) => group.items)
				.find((link) => link.to === view.value)
		: null
)

const STEP_PARTS = { brand: 'brand', first_milestone: 'goal' }
const hovered = (part) =>
	STEP_PARTS[props.step?.name] === part && 'bg-surface-gray-3'

const barWidth = (row) => BAR_WIDTHS[row % BAR_WIDTHS.length]
const iconFor = (name) => (typeof name === 'string' ? icons[name] : name)

const loginLabels = computed(() => ({
	title: __('Sign In'),
	subtitle: __('Welcome! Please sign in to continue.'),
	email: __('Email'),
	password: __('Password'),
	forgot: __('Forgot password?'),
	submit: __('Continue'),
}))
</script>

<style scoped>
/* The list's columns follow the browser width, which is the whole screen here, not the
   preview. Cards take the width the app gives them on this screen: the screen less the
   224px sidebar and the list's padding and gaps, over the app's three or four columns.
   A fixed count, not auto-fill: the page is cut at the window's edge and the cards run
   on past it, as the app's would. */
.app-columns :deep(.grid.gap-5) {
	grid-template-columns: repeat(3, calc((100vw - 304px) / 3));
}
@media (min-width: 1536px) {
	.app-columns :deep(.grid.gap-5) {
		grid-template-columns: repeat(4, calc((100vw - 324px) / 4));
	}
}
</style>
