<template>
	<SettingsLayout :title="title" :show-back="true" @back="requestBack">
		<template #title-badge>
			<Badge
				v-if="detail?.stale"
				variant="subtle"
				theme="amber"
				size="sm"
				:label="__('Stale')"
			/>
			<Badge
				v-if="form.dirty.value"
				variant="subtle"
				theme="amber"
				size="sm"
				:label="__('Not Saved')"
			/>
		</template>

		<template #header-actions>
			<Button
				variant="solid"
				:disabled="!form.canSubmit.value || form.locked.value"
				:loading="form.saving.value"
				:label="__('Save')"
				@click="form.save"
			/>
		</template>

		<div
			v-if="resource.loading && !detail && !isNew"
			class="flex h-full items-center justify-center"
		>
			<LoadingIndicator class="w-4" />
		</div>

		<template v-else-if="detail || isNew">
			<div class="grid shrink-0 grid-cols-1 items-start gap-5 md:grid-cols-2">
				<FormControl
					v-model="form.draft.label"
					type="text"
					size="sm"
					variant="subtle"
					:required="true"
					:label="__('Name')"
					:placeholder="__('Name')"
					:disabled="form.locked.value"
					maxlength="140"
				/>
				<FormControl
					v-model="form.draft.type"
					type="select"
					size="sm"
					variant="subtle"
					:required="true"
					:label="__('Visibility')"
					:options="visibilityOptions"
					:disabled="form.locked.value"
				/>
			</div>

			<Tabs v-model="activeTab" :tabs="tabs" class="workspace-tabs mt-8">
				<template #tab-panel="{ tab }">
					<div class="tab-panel-content mt-4">
						<WorkspaceChannels
							v-if="tab.value === 'channels'"
							:key="detail?.name ?? ''"
							:workspace="detail?.name ?? ''"
							:raven-workspace="detail?.raven_workspace"
							:unsaved="isNew"
							@open="(row) => emit('open-channel', row)"
							@new="emit('new-channel', detail?.name ?? '')"
						/>
						<WorkspaceMembers v-else :workspace="detail?.name ?? ''" />
					</div>
				</template>
			</Tabs>
		</template>

		<EmptyStateLayout
			v-else
			:name="__('Workspace')"
			:title="__('Could not load this workspace')"
			icon="lucide-messages-square"
			:description="
				__('It may have been deleted, or the request did not get through.')
			"
		>
			<Button
				variant="subtle"
				:loading="resource.loading"
				:label="__('Retry')"
				@click="reload"
			/>
		</EmptyStateLayout>
	</SettingsLayout>

	<UnsavedChangesDialog v-model:open="leaveOpen" @confirm="leave" />
</template>

<script setup lang="ts">
// The unsaved marker sits beside the title, not beside the button, following
// CRM's SettingsPage.
// Workspace detail: CRM's Settings/Sla/SlaPolicyView shell (back arrow + title on
// the left, Save on the right) around the General / Channels / Members tab set
// Raven's own settings/Workspaces/ViewWorkspace.tsx uses for the same record.
//
// A record that does not exist yet is the same page, which is SlaPolicyView's
// shape too: it titles an unsaved policy "New SLA Policy" and its one action is
// labelled Save whether the record exists or not (SlaPolicyView.vue:9, :34). So
// there is no Create button here, the button never changes under the user, and
// the page it sits on never changes shape either.
//
// Name and Visibility sit above the tab strip, as SlaPolicyView puts a policy's
// own name above its tabs: they describe the record itself, so they are not one
// of the things it contains. That also puts them on screen wherever you are,
// which is why the "Not Saved" badge and Save no longer come and go with the
// tab. Both are marked required so the asterisk is frappe-ui's own indicator,
// which carries "(required)" for a screen reader rather than being colour and
// punctuation alone.
//
// The draft lives in useWorkspaceGeneral, owned here, so the header can read
// `dirty` without reaching into a tab.
//
// The header holds only what acts on the record as a whole, Save. A workspace
// mapping has no on/off of its own: the channels under it carry that, and it is
// their sync that Enabled ever governed. "Open in Raven", and everything else
// done *to* a mapping rather than inside it, lives on the mapping's row in the
// list that led here, so there is one place to look for it whichever page you
// are on.
import {
	Badge,
	Button,
	FormControl,
	LoadingIndicator,
	Tabs,
	toast,
} from 'frappe-ui'
import type { TabValue } from 'frappe-ui'
import { computed, reactive, ref, watch } from 'vue'
import { useFrappePostCall, type FrappeError } from '@/data'
import EmptyStateLayout from '@/components/Layouts/EmptyStateLayout.vue'
import SettingsLayout from '@/components/Layouts/settings/desktop/SettingsLayout.vue'
import { useWorkspaceGeneral } from '@/composables/raven/useWorkspaceGeneral'
import UnsavedChangesDialog from './UnsavedChangesDialog.vue'
import WorkspaceChannels from './WorkspaceChannels.vue'
import WorkspaceMembers from './WorkspaceMembers.vue'
import type { MappingRow } from '@/composables/raven/useMappingList'
import type { WorkspaceDetail, WorkspaceVisibility } from '@/types'

// An empty name is the new-record page: nothing is written until Create is
// clicked. Clicking New in the list used to POST create_workspace, so an
// accidental click left a live Raven workspace behind.
const props = defineProps<{ name: string; label: string }>()
const emit = defineEmits<{
	back: []
	/** Saving a rename moves the mapping's docname; the owner has to adopt it. */
	renamed: [name: string]
	/** The docname Create produced. Adopted the same way a rename is, which is
	 *  what turns this page into the detail page for what was just made. */
	created: [name: string]
	// The Raven workspace id rides along because a channel's Raven URL is nested
	// under it, and the channel payload carries only its mapping's workspace.
	'open-channel': [row: MappingRow]
	/** Create on the Channels tab: a new-channel page, not a write. Carries the
	 *  workspace mapping's docname, which create_channel needs. */
	'new-channel': [workspace: string]
}>()

const isNew = computed<boolean>(() => !props.name)

const activeTab = ref<TabValue>('channels')

const VISIBILITIES: WorkspaceVisibility[] = ['Public', 'Private']

const visibilityOptions = VISIBILITIES.map((value) => ({
	label: __(value),
	value,
}))

// What the workspace *contains*. What it is, its name and its visibility, sits
// above the strip, and what can be done to the record itself lives on its row in
// the list, so there is no General tab holding one field and two buttons.
const tabs = [
	{ value: 'channels', label: __('Channels'), iconLeft: 'lucide-hash' },
	{ value: 'members', label: __('Members'), iconLeft: 'lucide-users' },
]

// Three states, not two: in flight, loaded, and failed. A failure only toasts, so
// a failed fetch leaves `data` null with `loading` false, the same shape as "not
// loaded yet". A spinner gated on the data alone therefore spins for as long as
// the tab is open, with nothing on the page to retry from. ChannelView gates its
// own on `loading` for this reason.
const workspaceCall = useFrappePostCall<{ message: WorkspaceDetail }>(
	'raven_integration.api.get_workspace'
)
const resource = reactive({
	data: null as WorkspaceDetail | null,
	loading: workspaceCall.loading,
})

const detail = computed<WorkspaceDetail | null>(() => resource.data)

function reload(): void {
	if (isNew.value) return
	workspaceCall.call({ name: props.name }).then(
		({ message }) => (resource.data = message),
		(err: FrappeError) =>
			toast.error(err?.messages?.[0] ?? __('Could not load the workspace'))
	)
}

watch(() => props.name, reload, { immediate: true })

const title = computed<string>(() =>
	isNew.value
		? __('New Workspace')
		: detail.value?.workspace_label ?? props.label
)

const form = useWorkspaceGeneral(detail, reload, {
	onRenamed: (next) => emit('renamed', next),
	isNew: () => isNew.value,
	onCreated: (next) => emit('created', next),
})

// Going back with edits in hand asks first. A half-filled new record counts:
// `form.dirty` reads true on any typed name or changed visibility while there is
// no record behind the page.
const leaveOpen = ref(false)

function requestBack(): void {
	if (!form.dirty.value) {
		emit('back')
		return
	}
	leaveOpen.value = true
}

function leave(): void {
	leaveOpen.value = false
	emit('back')
}
</script>

<style scoped>
/* Only a tab's row list scrolls (SettingsTable.vue). frappe-ui's TabsRoot and
   panel bound nothing, so every layer down to it must be a bounded,
   non-scrolling flex column (`min-h-0` or `overflow: hidden`). */
/* These two bound the height, which is what lets the row list below be the only
   thing that scrolls, take that away and the whole panel scrolls as one again.
   `overflow: hidden` is how they bound it, so it stays.
   What it must not do is clip a hovered row's surface. That surface is 12px
   wider than the content column on each side (SettingsTable's `-mx-3`, which is
   what lets it float free of its own text) and both these boxes sit on exactly
   that column, so either one is enough to slice it square, which is why only
   the tabs ever showed the cut, while the same table on Settings > Zoom and on
   the workspace list, neither inside a tab panel, always rounded correctly.
   The clip edge is the padding box, so widening that is enough and the clipping
   itself can stay strict: each takes 12px as padding and gives it back as a
   negative margin. The content box lands exactly where it did, the box that
   clips grows by the overhang, and the inner one still fits its parent's.
   `overflow: clip` with `overflow-clip-margin` reads as the tidier answer and is
   a trap, clip is not a scroll container, so the height stops being bounded and
   the panel scrolls as one again. */
.workspace-tabs,
.workspace-tabs :deep([role='tabpanel']) {
	margin-inline: -0.75rem;
	padding-inline: 0.75rem;
	overflow: hidden;
}

/* Else the tall panel squeezes the strip below its content height. */
.workspace-tabs :deep([role='tablist']) {
	flex-shrink: 0;
}

.tab-panel-content {
	display: flex;
	min-height: 0;
	flex: 1 1 auto;
	flex-direction: column;
}
</style>
