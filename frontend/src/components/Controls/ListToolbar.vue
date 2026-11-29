<template>
	<div class="space-y-3 px-5 pb-5 pt-4">
		<!-- Below @2xl the status tabs take a row of their own and scroll inside it. -->
		<div class="flex flex-wrap items-center gap-2">
			<FormControl
				v-model="search"
				type="text"
				class="min-w-0 flex-1 @2xl:max-w-sm"
				:placeholder="searchLabel"
				:aria-label="searchLabel"
			>
				<template #prefix>
					<span class="lucide-search size-4 text-ink-gray-5" />
				</template>
			</FormControl>
			<span class="hidden flex-1 @2xl:block" />
			<div
				v-if="tabs.length"
				class="order-last w-full overflow-x-auto @2xl:order-none @2xl:w-auto"
			>
				<TabButtons
					v-model="tab"
					:options="tabs"
					class="!w-fit shrink-0"
					data-testid="status-tabs"
				/>
			</div>
			<Button
				:variant="showFilters ? 'outline' : 'subtle'"
				:aria-expanded="showFilters"
				data-testid="filters-button"
				@click="showFilters = !showFilters"
			>
				<template #prefix>
					<span class="lucide-list-filter size-4" />
				</template>
				{{ __('Filters') }}
				<template v-if="activeFilterCount" #suffix>
					<Badge :label="String(activeFilterCount)" />
				</template>
			</Button>
		</div>

		<div v-if="showFilters" class="flex flex-wrap items-center gap-2">
			<slot name="filters" />
			<Button v-if="activeFilterCount" variant="ghost" @click="emit('clear')">
				{{ __('Clear filters') }}
			</Button>
		</div>
		<slot />
	</div>
</template>

<script setup lang="ts">
import { Badge, Button, FormControl, TabButtons } from 'frappe-ui'

/** Search, status tabs and a Filters toggle above a course or batch list. */
defineProps<{
	searchLabel: string
	tabs: { label: string; value: string }[]
	activeFilterCount: number
}>()
const emit = defineEmits<{ clear: [] }>()

const search = defineModel<string>('search', { required: true })
const tab = defineModel<string>('tab', { required: true })
const showFilters = defineModel<boolean>('showFilters', { required: true })
</script>
