<template>
	<div
		class="motion-safe:animate-pulse"
		:class="{ 'rounded-5 border border-outline-gray-2 p-2': bordered }"
		aria-hidden="true"
	>
		<div
			v-for="row in rows"
			:key="row"
			class="flex h-9 items-center gap-2 px-2"
		>
			<div v-if="icon" class="size-4 shrink-0 rounded-4 bg-surface-gray-2" />
			<SkeletonText
				v-for="column in columns"
				:key="column"
				text="text-p-base"
				:width="WIDTHS[(row + column) % WIDTHS.length]"
				class="flex-1"
			/>
		</div>
	</div>
</template>
<script setup lang="ts">
import SkeletonText from '@/components/Skeletons/SkeletonText.vue'

/** 36px rows of text, optionally led by an icon and framed by a border. */
withDefaults(
	defineProps<{
		rows?: number
		columns?: number
		icon?: boolean
		bordered?: boolean
	}>(),
	{ rows: 3, columns: 1, icon: false, bordered: false }
)

const WIDTHS = ['w-2/3', 'w-1/2', 'w-3/5', 'w-2/5']
</script>
