<template>
	<div class="ai-lesson-block">
		<CourseFinish v-if="kind === 'finish'" :course="course" />
		<div
			v-else-if="state.error"
			class="rounded-7 bg-surface-gray-1 px-5 py-4 text-p-base text-ink-gray-7"
		>
			{{ state.error }}
		</div>
		<div
			v-else-if="!state.data"
			class="h-64 animate-pulse rounded-7 bg-surface-gray-1"
		/>
		<div
			v-else-if="kind === 'lumi'"
			class="flex h-[72vh] min-h-[520px] flex-col overflow-hidden rounded-7 border border-outline-gray-1"
		>
			<TeachStep
				class="min-h-0 flex-1"
				in-lesson
				:activity="activity"
				:assignment="lesson"
				:ideas="state.data.ideas || []"
				@refresh="load"
				@next="next"
			/>
		</div>
		<div
			v-else-if="kind === 'roleplay'"
			class="flex flex-col"
			:class="
				roleplayStage === 'brief'
					? ''
					: 'h-[72vh] min-h-[520px] overflow-hidden rounded-7 border border-outline-gray-1'
			"
		>
			<RolePlayStep
				class="min-h-0 flex-1"
				in-lesson
				:activity="activity"
				:assignment="lesson"
				@stage="(stage: string) => (roleplayStage = stage)"
				@refresh="load"
				@next="next"
			/>
		</div>
		<ScenarioStep
			v-else-if="kind === 'scenario'"
			:activity="activity"
			:assignment="lesson"
			@answered="load"
			@next="next"
		/>
	</div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { call } from 'frappe-ui'
import TeachStep from '@/components/Goals/steps/TeachStep.vue'
import RolePlayStep from '@/components/Goals/steps/RolePlayStep.vue'
import ScenarioStep from '@/components/Goals/steps/ScenarioStep.vue'
import CourseFinish from '@/components/Courses/CourseFinish.vue'
import { courseLessonApi, provideLearnerApi } from '@/composables/useLearnerApi'
import type { AIBlockKind } from '@/utils/aiLessonBlock'

const props = defineProps<{
	kind: AIBlockKind
	lesson: string
	course: string
}>()

// The steps were written for skills; here the lesson stands where the assignment did.
provideLearnerApi(courseLessonApi)

const ACTIVITY_TYPES: Record<string, string> = {
	lumi: 'Lesson',
	roleplay: 'Role-play',
	scenario: 'Scenario',
}

// The brief reads as part of the lesson; the conversation gets a box of its own.
const roleplayStage = ref('brief')

const state = reactive<{ data: Record<string, any> | null; error: string }>({
	data: null,
	error: '',
})

const load = async () => {
	if (props.kind === 'finish') return
	try {
		state.data = await call('lms.lms.ai.api.ai_lesson_state', {
			lesson: props.lesson,
		})
		state.error = ''
	} catch (err) {
		state.error =
			(err as { messages?: string[] }).messages?.[0] ||
			__('This part of the lesson could not load.')
	}
}

// The shape a skill step reads: one activity, first and only of its lesson.
const activity = computed(() => ({
	index: 0,
	activity_type: ACTIVITY_TYPES[props.kind],
	title: state.data?.title,
	content: state.data?.content || {},
	evidence: state.data?.evidence,
	done: state.data?.done,
}))

const next = () => window.dispatchEvent(new CustomEvent('lms:lesson-next'))

onMounted(load)
</script>
