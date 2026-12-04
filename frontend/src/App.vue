<template>
	<!-- Reka stamps dir="ltr" on tabs, radio groups and menus unless told. -->
	<ConfigProvider :dir="textDirection()">
		<FrappeUIProvider>
			<Layout class="isolate text-p-base">
				<router-view :route="background" />
			</Layout>
			<router-view v-if="background" />
			<NotificationPanel />
			<MakeItMinePanel
				v-if="canHaveDraft"
				v-model:shown="makeItMineShown"
				:user="userResource.data.name"
				:onExample="onExample && !hasOwnCourse"
				:onBatch="onExampleBatch"
				:canConnectAi="canConnectAi"
			/>
			<ContinueCoursePanel
				v-if="canHaveDraft && !makeItMineShown"
				:user="userResource.data.name"
				:besideHelp="helpPanelOpen"
			/>
			<InstallPrompt v-if="isMobile && !settings.data?.disable_pwa" />
			<Dialogs />
		</FrappeUIProvider>
	</ConfigProvider>
</template>
<script setup>
import { FrappeUIProvider } from 'frappe-ui'
import { ConfigProvider } from 'reka-ui'
import { textDirection } from '@/utils/textDirection'
import { Dialogs } from '@/utils/dialogs'
import { computed, ref } from 'vue'
import { useScreenSize } from './utils/composables'
import { useSettings } from '@/stores/settings'
import { useRoute, useRouter } from 'vue-router'
import { formBackgroundPath } from '@/composables/useFormRoute'
import { useDialogLayering } from '@/composables/dialogLayering'
import DesktopLayout from './components/Layouts/pages/desktop/DesktopLayout.vue'
import MobileLayout from './components/Layouts/pages/mobile/MobileLayout.vue'
import NoSidebarLayout from './components/Layouts/pages/desktop/NoSidebarLayout.vue'
import InstallPrompt from './components/InstallPrompt.vue'
import NotificationPanel from '@/components/Notifications/NotificationPanel.vue'
import ContinueCoursePanel from '@/components/ContinueCoursePanel.vue'
import MakeItMinePanel from '@/components/MakeItMinePanel.vue'
import { useExamples } from '@/composables/useExamples'
import { helpOpen } from '@/utils/help'
import { usersStore } from '@/stores/user'

const { isMobile } = useScreenSize()
const route = useRoute()
const { userResource } = usersStore()

// The panel lives here, not in the sidebar, so it shows on every layout: the
// mobile one and the pages without a sidebar have no AppSidebar. Only people
// who can author a course get it, so a student never pays for the call.
const canHaveDraft = computed(() => {
	const user = userResource.data
	return Boolean(user?.name && (user.is_instructor || user.is_moderator))
})

// Connecting an AI provider is for the people who run Learning; lms.lms.ai.api.connect_ai checks the same.
const canConnectAi = computed(() => {
	const user = userResource.data
	return Boolean(user?.is_moderator || user?.is_system_manager)
})

// The example course and batch offer to become the admin's own, in ContinueCoursePanel's corner.
const { onExample, onExampleBatch, hasOwnCourse } = useExamples(
	() => canHaveDraft.value
)
const makeItMineShown = ref(false)

// The Help panel is the sidebar's, and is gone with the sidebar on the layouts
// without one even though its open flag outlives the sidebar.
const helpPanelOpen = computed(
	() => !isMobile.value && !noSidebar.value && helpOpen.value
)

// Settings is mounted with the sidebar at app start, so its teleport anchor is
// always first in <body> however late it opens. Order the overlays by when they
// were opened instead, and make the covered ones inert.
useDialogLayering()
const router = useRouter()
const { settings } = useSettings()

const isAncestorOfCurrent = (resolved) =>
	resolved.matched.length <= route.matched.length &&
	resolved.matched.every((record, index) => route.matched[index] === record)

const isLoaded = (resolved) =>
	resolved.matched.every((record) =>
		Object.values(record.components ?? {}).every(
			(component) => typeof component !== 'function'
		)
	)

// A form route renders a Dialog. Without this, the page it was opened from
// unmounts and the dialog floats over a blank app: openFormRoute stamps the
// left-behind location into history.state, and the Layout's router-view
// renders THAT location while a second router-view renders the modal on top.
// history.state is non-reactive, so touching `route.fullPath` first is what
// re-runs this, since vue-router writes state before assigning currentRoute.
const background = computed(() => {
	void route.fullPath
	const stored = formBackgroundPath(router)
	if (!stored) return undefined

	const resolved = router.resolve(stored)
	// A background that no longer matches anything real would paint the 404 page
	// under the dialog.
	if (!resolved.matched.length || resolved.name === 'NotFound') {
		return undefined
	}
	// Never render the modal twice.
	if (resolved.fullPath === route.fullPath) return undefined
	// Most form routes are CHILDREN of the page that opens them, so the page is
	// already mounted as the modal's own ancestor; rendering it here as well
	// would draw the list twice.
	if (isAncestorOfCurrent(resolved)) return undefined
	// Only pages whose lazy chunk is already loaded can be rendered
	// synchronously. Unloaded is the reload case, which then behaves like a
	// cold deep link: the modal stands alone.
	if (!isLoaded(resolved)) return undefined

	return resolved
})

// The Layout wraps the background when there is one, so it is that page — not
// the modal floating above it — that decides whether a sidebar belongs here.
const layoutRoute = computed(() => background.value ?? route)

// Derive the layout from the route, not a navigation guard: flipping it in
// beforeEach re-mounts <router-view> while the old page still shows,
// flashing it back into view before the new route resolves.
const noSidebar = computed(
	() =>
		Boolean(layoutRoute.value.query.fromLesson) ||
		layoutRoute.value.path === '/setup'
)

const Layout = computed(() => {
	if (noSidebar.value) {
		return NoSidebarLayout
	}
	if (isMobile.value) {
		return MobileLayout
	}
	return DesktopLayout
})
</script>
