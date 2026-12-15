<template>
	<div ref="root" class="flex items-center gap-2">
		<Popover
			:open="menuShown"
			trigger="manual"
			align="end"
			:portal-to="root || undefined"
			:auto-focus="false"
			:dismissible="false"
		>
			<template #trigger>
				<Button
					variant="subtle"
					class="ring-outline-gray-4 transition-[box-shadow,transform,background-color] duration-150"
					:class="[
						importOpen && 'ring-2',
						pressing && 'scale-95 !bg-surface-gray-4',
					]"
				>
					{{ __('Import') }}
				</Button>
			</template>
			<div class="flex flex-col gap-0.5 p-1.5">
				<ItemListRow
					v-for="option in options"
					:key="option.label"
					:active="option.active"
					class="transition-colors duration-500"
				>
					<template #prefix>
						<span
							:class="option.icon"
							class="size-4 shrink-0 text-ink-gray-6"
						/>
					</template>
					{{ option.label }}
				</ItemListRow>
			</div>
		</Popover>
		<Button
			variant="solid"
			class="ring-outline-gray-4 transition-shadow duration-300"
			:class="fromScratch && 'ring-2'"
		>
			<template #prefix>
				<span class="lucide-plus size-4" />
			</template>
			{{ __('New Course') }}
		</Button>
	</div>
</template>

<script setup lang="ts">
import { Button, ItemListRow, Popover } from 'frappe-ui'
import { computed, onBeforeUnmount, ref, watch } from 'vue'

/**
 * The Courses header on the tool question: the Import menu opens to show where
 * existing courses come in. A spreadsheet tool lights its import; starting
 * from nothing points at New Course instead.
 */
const props = defineProps<{ tool?: string }>()

// Tools whose content comes in best from a spreadsheet.
const SPREADSHEET_TOOLS = ['Spreadsheets', 'Google Drive', 'Notion']
// Played as a click: the button lights, is pressed, and the menu opens as it lets go.
const PRESS_AT_MS = 450
const PRESS_MS = 160

const root = ref<HTMLElement | null>(null)
const fromScratch = computed(() => props.tool === 'No LMS yet')
const importOpen = computed(() => !fromScratch.value)
const menuShown = ref(false)
const pressing = ref(false)

const options = computed(() => [
	{
		label: __('Import from a spreadsheet'),
		icon: 'lucide-upload',
		active: SPREADSHEET_TOOLS.includes(props.tool || ''),
	},
	{ label: __('Import via ZIP'), icon: 'lucide-folder-plus', active: false },
])

let timers: ReturnType<typeof setTimeout>[] = []
const clearTimers = () => timers.splice(0).forEach(clearTimeout)

watch(
	importOpen,
	(open) => {
		clearTimers()
		pressing.value = false
		if (!open) return (menuShown.value = false)
		timers.push(
			setTimeout(() => (pressing.value = true), PRESS_AT_MS),
			setTimeout(() => {
				pressing.value = false
				menuShown.value = true
			}, PRESS_AT_MS + PRESS_MS)
		)
	},
	{ immediate: true }
)
onBeforeUnmount(clearTimers)
</script>

<style scoped>
/* The app's menus open in one quick fade. This one opens slower, growing from
   the button it drops from, so it reads as a click beside the question. */
@media (prefers-reduced-motion: no-preference) {
	:deep([data-slot='content'][data-state='open']) {
		transform-origin: var(--reka-popover-content-transform-origin);
		animation: preview-menu-open 380ms cubic-bezier(0.16, 1, 0.3, 1);
	}
}

@keyframes preview-menu-open {
	from {
		opacity: 0;
		transform: translateY(-8px) scale(0.94);
	}
}
</style>
