<template>
	<PageHeader
		v-if="!fromLesson"
		:breadcrumbs="breadcrumbs"
		:loading="titleLoading"
	>
		<template #actions>
			<AssessmentAuthors doctype="LMS Assignment" :name="assignmentID" />
		</template>
	</PageHeader>
	<div class="overflow-hidden h-[calc(100vh-3.2rem)]">
		<Assignment
			:key="`${assignmentID}-${submissionName}`"
			:assignmentID="assignmentID"
			:submissionName="submissionName"
			:showTitle="!fromLesson"
		/>
	</div>
</template>
<script setup lang="ts">
import { usePageMeta } from 'frappe-ui'
import { useFrappeGetCall } from '@/data'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import { computed, inject, onMounted, ref } from 'vue'
import { sessionStore } from '../stores/session'
import Assignment from '@/components/Assignment.vue'
import AssessmentAuthors from '@/components/Assessment/AssessmentAuthors.vue'
import { provideStudentView } from '@/composables/useStudentView'
import type { UserResource } from '@/composables/useStudentView'

const user = inject<UserResource>('$user')!
const fromLesson = ref(false)
const { brand } = sessionStore()

// Old lesson-iframe links carry Student View in the URL. Honoured so a moderator
// on such a link never sees the Grading panel for their own submission.
const studentView = ref(
	new URLSearchParams(window.location.search).get('studentView') === '1'
)
provideStudentView(user, () => studentView.value)

const props = withDefaults(
	defineProps<{
		assignmentID: string
		submissionName?: string
	}>(),
	{ submissionName: 'new' }
)

const { data: title, isLoading: titleLoading } = useFrappeGetCall<{
	message: { title: string }
}>('lms.lms.doctype.lms_assignment.lms_assignment.get_assignment', {
	name: props.assignmentID,
})

onMounted(() => {
	if (new URLSearchParams(window.location.search).get('fromLesson')) {
		fromLesson.value = true
	}
})

const assignmentTitle = computed<string>(
	() => title.value?.message?.title || __('Assignment')
)

const breadcrumbs = computed(() => {
	const crumbs = [
		{
			label: __('Assignments'),
			route: { name: 'Assignments' },
		},
		{
			label: __('Submissions'),
			route: { name: 'AssignmentSubmissions' },
		},
		{
			label: assignmentTitle.value,
			route: {
				name: 'AssignmentSubmission',
				params: {
					assignmentID: props.assignmentID,
				},
			},
		},
	]
	return crumbs
})

usePageMeta(() => {
	return {
		title: assignmentTitle.value,
		icon: brand.favicon,
	}
})
</script>
