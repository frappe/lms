<template>
	<div aria-hidden="true">
		<SkeletonLoader variant="header" />
		<div class="flex">
			<SkeletonLoader
				variant="editor-content"
				class="min-w-0 flex-1 sm:border-e"
			/>
			<ListSkeleton
				v-if="!isCompact && chaptersOpen"
				icon
				:rows="8"
				class="hidden w-[30%] min-w-72 shrink-0 p-3 @2xl:block"
			/>
		</div>
	</div>
</template>
<script setup lang="ts">
import SkeletonLoader from '@/components/SkeletonLoader.vue'
import ListSkeleton from '@/components/Skeletons/ListSkeleton.vue'
import { useScreenSize } from '@/utils/composables'

/** pages/Lesson.vue before its lesson arrives: header, body, chapters. */
defineProps<{ chaptersOpen: boolean }>()

const { isCompact } = useScreenSize()
</script>
