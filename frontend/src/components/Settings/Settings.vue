<template>
	<SettingsDialog v-model:open="show" v-model:tab="activeSlug" size="5xl">
		<template #title>{{ __('Settings') }}</template>
		<SettingsSidebar
			ref="nav"
			class="lms-settings-nav"
			:class="{ 'lms-settings-nav-rail': rail }"
		>
			<SettingsNavGroup v-for="group in tabs" :key="group.label">
				<template v-if="!rail" #label>
					<span class="text-xs-medium text-ink-gray-6">
						{{ __(group.label) }}
					</span>
				</template>
				<Tooltip
					v-for="item in group.items"
					:key="item.slug"
					:text="__(item.label)"
					:side="inlineEndSide()"
					:disabled="!rail"
				>
					<SettingsNavItem :value="item.slug">
						<template #prefix>
							<span :class="[item.icon, 'size-4 shrink-0 text-ink-gray-7']" />
						</template>
						<span :class="rail ? 'sr-only' : 'text-p-sm text-ink-gray-7'">{{
							__(item.label)
						}}</span>
					</SettingsNavItem>
				</Tooltip>
			</SettingsNavGroup>
		</SettingsSidebar>
		<SettingsContent class="min-w-0">
			<SettingsPanel
				v-for="item in items"
				:key="item.slug"
				:value="item.slug"
				class="min-w-0"
			>
				<SettingsFieldsPanel
					v-if="item.page.kind === 'fields'"
					:page="item.page"
					:title="__(item.label)"
					:data="sharedDocument(item.page)"
				/>
				<SettingsListPanel
					v-else-if="item.page.kind === 'list'"
					:page="item.page"
					:title="__(item.label)"
					:record="recordFor(item)"
					@update:record="(record) => openRecord(item, record)"
					@renamed="(name) => renameRecord(item, name)"
				/>
				<component
					v-else
					:is="item.page.component"
					:label="__(item.label)"
					v-bind="recordModel(item)"
				/>
			</SettingsPanel>
		</SettingsContent>
		<Dialog.Close as-child>
			<Button
				class="absolute end-1 top-1 z-30"
				variant="ghost"
				:label="__('Close')"
			>
				<template #icon>
					<span class="lucide-x size-4 text-ink-gray-9" />
				</template>
			</Button>
		</Dialog.Close>
	</SettingsDialog>
</template>
<script setup>
import {
	Button,
	Dialog,
	SettingsContent,
	SettingsDialog,
	SettingsNavGroup,
	SettingsNavItem,
	SettingsPanel,
	SettingsSidebar,
	Tooltip,
} from 'frappe-ui'
import { useElementSize } from '@vueuse/core'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useSettings } from '@/stores/settings'
import { settingsDocument } from '@/composables/useSettingsSource'
import { confirmLeave, installDirtyGuard } from '@/composables/useDirtyGuard'
import SettingsFieldsPanel from '@/components/Layouts/settings/desktop/SettingsFieldsPanel.vue'
import SettingsListPanel from '@/components/Layouts/settings/desktop/SettingsListPanel.vue'
import {
	isGroupVisible,
	isPermissionPending,
	settingsTree,
} from '@/components/Settings/settings'
import {
	pushSettingsHash,
	useSettingsHash,
} from '@/composables/useSettingsHash'
import { useScreenSize } from '@/utils/composables'
import { inlineEndSide } from '@/utils/textDirection'

const doctype = ref('LMS Settings')

// Beside an open Flow, or in any narrow window, the dialog loses its width to
// the nav first: below RAIL_BELOW the nav folds to its icons. Measured on the
// dialog's row, which the rail does not change, so the fold cannot flip back.
const RAIL_BELOW = 900
const nav = ref(null)
const { width: rowWidth } = useElementSize(
	computed(() => nav.value?.$el?.parentElement ?? null)
)
// On a phone the nav sits above the panel, where it already has the full width.
const { isMobile } = useScreenSize()
const rail = computed(
	() => rowWidth.value > 0 && rowWidth.value < RAIL_BELOW && !isMobile.value
)
const settingsStore = useSettings()

// The dirty guard, installed once for every settings form. Each form
// registers its own check; this is the single router hook that consults
// them, and must be removed on unmount or a remount would prompt twice.
const router = useRouter()
let removeDirtyGuard = null

// Tells openSettings there is something here to open. Nothing mounts this on a
// phone, and a moderator asking for Settings from a routed form there would
// otherwise have their form closed for a dialog that never appeared.
onMounted(() => {
	settingsStore.isSettingsMounted = true
	removeDirtyGuard = installDirtyGuard(router, () => confirmLeave())
	// A mailbox sign-in returns with ?email_oauth=, for the panel that started it to read.
	if (new URLSearchParams(window.location.search).has('email_oauth'))
		router.isReady().then(() => pushSettingsHash(router, 'email-accounts'))
})
onBeforeUnmount(() => {
	settingsStore.isSettingsMounted = false
	removeDirtyGuard?.()
	removeDirtyGuard = null
})

// The panel area is not gated on this document: only some pages write it,
// a list of Zoom accounts does not, and the ones that do already wait for
// their own source to load, so gating here only blanked the rest.
const data = settingsDocument(doctype.value, doctype.value)

// Handed down so a page over this document does not enter it a second time.
// A page over any other doctype gets nothing: passing it would hand a Zoom
// account form the wrong document to write.
const sharedDocument = (page) =>
	'doc' in page.source && page.source.doc === doctype.value ? data : undefined

const tabs = computed(() => {
	return settingsTree
		.filter(isGroupVisible)
		.map((tab) => {
			return {
				...tab,
				items: tab.items.filter((item) => {
					return !item.condition || item.condition()
				}),
			}
		})
		.filter((tab) => tab.items.length)
})

const {
	items,
	isOpen,
	activeTab,
	activeRecord,
	selectTab,
	selectRecord,
	replaceRecord,
	close,
} = useSettingsHash(tabs, isPermissionPending)

// The hash owns the dialog: it is open because the URL says so, and dismissing
// it navigates rather than flipping a flag no one else can see.
const show = computed({
	get: () => isOpen.value,
	set: (value) => {
		if (!value && !isCloudOverlayOpen()) close()
	},
})

// A Cloud panel's menus and dialogs live in a shadow root the dialog can't
// see, so their Esc and outside clicks would close Settings too
const isCloudOverlayOpen = () =>
	!!document.querySelector('fc-cloud-settings[overlay-open]')

// Panels are keyed by slug, so this is what the nav emits back on a click.
const activeSlug = computed({
	get: () => activeTab.value?.slug ?? '',
	set: (slug) => {
		selectTab(items.value.find((item) => item.slug === slug) ?? null)
	},
})

// The hash owns the open record too, so a panel's model reads and writes
// it. Each panel gets only its own tab's record: unmounting a hidden panel
// isn't guaranteed, so a still-mounted panel must not adopt another tab's.
const recordFor = (item) =>
	activeTab.value?.slug === item.slug ? activeRecord.value : null

const openRecord = (item, record) => {
	if (activeTab.value?.slug !== item.slug) return
	selectRecord(record)
}

// A custom page that owns records gets the same pair a list panel does:
// the record it's on, and a way to say it moved. Bound only where the item
// declares `records`, since an undeclared listener falls through as an
// attribute, and Vue warns about that on components that render a fragment.
const recordModel = (item) =>
	item.records
		? {
				record: recordFor(item),
				'onUpdate:record': (record) => openRecord(item, record),
		  }
		: {}

// A renamed record is the same record under a new name, so its hash entry
// is rewritten rather than a second one pushed, keeping Back intact.
// Otherwise a refresh deep-links to a document the server has forgotten.
const renameRecord = (item, name) => {
	if (activeTab.value?.slug !== item.slug) return
	replaceRecord(name)
}
</script>
