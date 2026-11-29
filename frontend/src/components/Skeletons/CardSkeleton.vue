<template>
	<div
		class="flex h-full flex-col gap-1.5 rounded-6 border border-outline-gray-2 bg-surface-base p-3 motion-safe:animate-pulse"
		aria-hidden="true"
	>
		<div
			v-if="image"
			class="mb-1.5 h-40 shrink-0 rounded-4 bg-surface-gray-2"
		/>
		<SkeletonText text="text-base-semibold leading-snug" width="w-2/3" strong />
		<SkeletonText :lines="lines" />
		<div v-if="footer" class="mt-auto flex items-center justify-between pt-3">
			<div class="h-5 w-20 rounded-4 bg-surface-gray-2" />
			<div class="h-5 w-10 rounded-4 bg-surface-gray-2" />
		</div>
	</div>
</template>
<script setup lang="ts">
import SkeletonText from '@/components/Skeletons/SkeletonText.vue'

/** A bordered card: optional image, a title, body lines, optional footer. */
withDefaults(
	defineProps<{ image?: boolean; lines?: number; footer?: boolean }>(),
	{ image: false, lines: 2, footer: false }
)
</script>
