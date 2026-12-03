<template>
	<DraftPage
		kind="course"
		:form="form"
		:doc="form.resource.doc"
		:canCreate="canCreateCourse()"
	>
		<CourseOverview :course="course" />
	</DraftPage>
</template>

<script setup lang="ts">
import { computed, inject, reactive } from 'vue'
import { useOnboarding } from '@framework/ui/components/Onboarding/index'
import DraftPage from '@/components/InlineEdit/DraftPage.vue'
import CourseOverview from '@/pages/Courses/CourseOverview.vue'
import { chaptersToCreate, useCourseDraft } from '@/composables/useCourseDraft'
import { useSettings } from '@/stores/settings'
import { canCreateCourse } from '@/utils'
import { seesOnboarding } from '@/utils/onboarding'
import type { CourseDetails, Resource, SessionUser } from '@/types'

const user = inject<SessionUser>('$user')!
const { updateOnboardingStep } = useOnboarding('learning')

// Whoever creates the course usually teaches it. Administrator is a system
// account, never an instructor.
const creator = user.data?.name
const form = useCourseDraft(
	creator && creator !== 'Administrator' ? creator : null,
	onCreated,
	useSettings().settings.data?.primary_currency
)

function onCreated(name: string): void {
	if (!seesOnboarding(user.data)) return
	updateOnboardingStep('create_first_course', true, false, () => {
		localStorage.setItem('firstCourse', name)
	})
	const outline = chaptersToCreate(form.draftChapters.value)
	if (outline.length) updateOnboardingStep('create_first_chapter')
	if (outline.some((chapter) => chapter.lessons.length)) {
		updateOnboardingStep('create_first_lesson')
	}
}

const course = reactive({
	data: computed(
		() =>
			({
				...form.resource.doc,
				name: '',
				title: form.resource.doc?.title?.trim() || '',
				instructors: [],
			} as unknown as CourseDetails)
	),
}) as unknown as Resource<CourseDetails | null>
</script>
