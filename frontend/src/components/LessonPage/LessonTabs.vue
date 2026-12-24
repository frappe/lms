<template>
	<div
		v-if="tabs.length"
		ref="container"
		class="mt-10 pb-20 pt-5 border-t px-5"
		:class="{ 'narrow-column': narrowColumn }"
	>
		<TabButtons
			v-if="tabs.length > 1"
			:options="tabs"
			v-model="currentTab"
			class="w-fit mb-10"
		/>
		<Notes
			v-if="currentTab === 'Notes'"
			:key="lessonName"
			:lesson="lessonName"
			v-model:notes="notes"
			@updateNotes="emit('updateNotes')"
		/>
		<Discussions
			v-else-if="showDiscussions"
			:title="__('Questions')"
			:doctype="'Course Lesson'"
			:docname="lessonName"
			:key="lessonName"
			:emptyStateText="__('Ask a question to get help from the community.')"
		/>
	</div>
</template>
<script setup lang="ts">
import { ref } from 'vue'
import { TabButtons } from 'frappe-ui'
import Discussions from '@/components/Discussions.vue'
import Notes from '@/components/Notes/Notes.vue'

defineProps<{
	tabs: { label: string; value: string }[]
	lessonName: string
	showDiscussions: boolean
	narrowColumn: boolean
}>()
const currentTab = defineModel<string | undefined>('currentTab')
const notes = defineModel<any>('notes')
const emit = defineEmits<{ (e: 'updateNotes'): void }>()

const container = ref<HTMLElement | null>(null)
defineExpose({
	scrollIntoView: (options: ScrollIntoViewOptions) =>
		container.value?.scrollIntoView(options),
})
</script>
