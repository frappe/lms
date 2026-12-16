<template>
	<header class="header-frame justify-between">
		<div class="flex h-7 items-center gap-2 motion-safe:animate-pulse">
			<div class="h-4 w-16 rounded-4 bg-surface-gray-2" />
			<div class="h-4 w-1 rounded-4 bg-surface-gray-2" />
			<div class="h-4 w-40 rounded-4 bg-surface-gray-3" />
		</div>
		<div class="flex shrink-0 items-center gap-2">
			<slot name="actions">
				<div class="flex gap-2 motion-safe:animate-pulse">
					<div class="h-7 w-20 rounded-4 bg-surface-gray-2" />
					<div class="h-7 w-24 rounded-4 bg-surface-gray-3" />
				</div>
			</slot>
		</div>
	</header>
	<div class="flex flex-col gap-5 p-5 motion-safe:animate-pulse">
		<SkeletonText text="text-lg-semibold" width="w-36" class="w-36" strong />
		<div class="flex items-center gap-3">
			<div class="h-7 w-80 rounded-6 bg-surface-gray-2" />
			<div class="h-7 w-44 rounded-4 bg-surface-gray-2" />
		</div>
	</div>
	<CardGridSkeleton
		class="px-5 pb-5"
		:count="8"
		columns="md:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4"
		:image="!batches"
		:lines="batches ? 7 : 4"
		footer
	/>
</template>

<script setup lang="ts">
import CardGridSkeleton from '@/components/Skeletons/CardGridSkeleton.vue'
import SkeletonText from '@/components/Skeletons/SkeletonText.vue'

/**
 * The Courses or Batches page as it looks while it loads, the same shapes as
 * its own card skeletons. Setup puts the owner's answers in the frame around
 * it, never in it: sample content beside the questions drew the eye away.
 */
defineProps<{ batches?: boolean }>()
</script>
