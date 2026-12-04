<template>
	<div
		v-if="empty"
		class="flex min-h-[60vh] flex-col items-center justify-center gap-3 motion-safe:animate-pulse"
		aria-hidden="true"
	>
		<div class="size-10 rounded-4 bg-surface-gray-2" />
		<SkeletonText text="text-lg-medium" width="w-40" class="w-40" strong />
		<SkeletonText width="w-64" class="w-64 max-w-full" />
	</div>
	<div v-else>
		<SkeletonText
			v-if="heading"
			text="text-lg-semibold"
			width="w-32"
			class="mb-4 w-32 motion-safe:animate-pulse"
			aria-hidden="true"
			strong
		/>
		<div class="grid grid-cols-1 gap-5" :class="columns">
			<CardSkeleton v-for="i in count" :key="i" :image :lines :footer />
		</div>
	</div>
</template>
<script setup lang="ts">
import CardSkeleton from '@/components/Skeletons/CardSkeleton.vue'
import SkeletonText from '@/components/Skeletons/SkeletonText.vue'

/** A grid of cards under an optional heading, or an empty state. */
withDefaults(
	defineProps<{
		count?: number
		/** Grid column classes past the one-column default. */
		columns?: string
		heading?: boolean
		empty?: boolean
		image?: boolean
		lines?: number
		footer?: boolean
	}>(),
	{
		count: 3,
		columns: '@lg:grid-cols-2 @4xl:grid-cols-3 @6xl:grid-cols-4',
		heading: false,
		empty: false,
		image: false,
		lines: 2,
		footer: false,
	}
)
</script>
