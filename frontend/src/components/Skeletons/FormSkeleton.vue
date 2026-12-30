<template>
	<div
		class="grid grid-cols-1 content-start gap-4 motion-safe:animate-pulse"
		:class="{ '@2xl:grid-cols-2': columns === 2 }"
		aria-hidden="true"
	>
		<div v-for="i in fields" :key="`field-${i}`" class="space-y-1.5">
			<SkeletonText text="text-sm leading-tighter" width="w-24" />
			<div class="h-7 rounded-4 bg-surface-gray-2" />
		</div>
		<div
			v-for="i in switches"
			:key="`switch-${i}`"
			class="flex items-start justify-between gap-4"
		>
			<div class="min-w-0 flex-1 space-y-1">
				<SkeletonText text="text-p-sm-medium" width="w-32" />
				<SkeletonText width="w-4/5" />
			</div>
			<div class="h-4 w-7 shrink-0 rounded-full bg-surface-gray-2" />
		</div>
		<div v-if="box" class="col-span-full space-y-1.5">
			<SkeletonText text="text-sm leading-tighter" width="w-24" />
			<div class="rounded-4 bg-surface-gray-2" :class="box" />
		</div>
	</div>
</template>
<script setup lang="ts">
import SkeletonText from '@/components/Skeletons/SkeletonText.vue'

/** Labelled inputs, then switch rows, then an optional full-width box. */
withDefaults(
	defineProps<{
		fields?: number
		switches?: number
		columns?: 1 | 2
		/** Height class of a trailing editor or table, e.g. `h-52`. */
		box?: string
	}>(),
	{ fields: 3, switches: 0, columns: 1, box: '' }
)
</script>
