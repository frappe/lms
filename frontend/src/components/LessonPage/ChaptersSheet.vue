<template>
	<div
		v-if="showButton"
		class="pointer-events-none sticky bottom-4 z-10 mt-auto flex justify-end px-4 pt-4"
	>
		<Button
			variant="outline"
			class="pointer-events-auto !h-11 !rounded-full !px-4 !shadow-lg"
			@click="open = true"
		>
			<template #prefix>
				<span class="lucide-layers size-4" />
			</template>
			{{ __('Chapters') }}
		</Button>
	</div>

	<BottomSheet v-model:open="open" :title="courseTitle">
		<StudentLessonSidebar
			class="px-2 pb-4"
			:courseName="courseName"
			:progress="progress"
			:withProgress="withProgress"
			:selectedLessonNumber="selectedLessonNumber"
			:completedLesson="completedLesson"
			:hideHeader="true"
			@select-lesson="open = false"
		/>
	</BottomSheet>
</template>
<script setup lang="ts">
import { BottomSheet, Button } from 'frappe-ui'
import StudentLessonSidebar from '@/components/StudentLessonSidebar.vue'

defineProps<{
	courseName: string
	courseTitle: string
	progress: number
	withProgress: boolean
	selectedLessonNumber: string
	completedLesson: string | null
	/** A floating button opens the sheet, unless the lesson has its own. */
	showButton: boolean
}>()
const open = defineModel<boolean>('open', { default: false })
</script>
