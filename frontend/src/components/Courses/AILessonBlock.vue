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
			class="-mx-5 flex h-[calc(100dvh-var(--sticky-stack-h))] min-h-[360px] flex-col overflow-hidden"
		>
			<TeachStep
				class="min-h-0 flex-1"
				:activity="activity"
				:lesson="lesson"
				:ideas="state.data.ideas || []"
				:title="state.data.title"
				:stepLabel="stepLabel?.() || ''"
				@refresh="load"
				@next="next"
			/>
		</div>
		<div
			v-else-if="kind === 'roleplay'"
			class="-mx-5 flex h-[calc(100dvh-var(--sticky-stack-h))] min-h-[360px] flex-col overflow-hidden"
		>
			<RolePlayStep
				class="min-h-0 flex-1"
				:activity="activity"
				:lesson="lesson"
				:stepLabel="stepLabel?.() || ''"
				@refresh="load"
				@next="next"
			/>
		</div>
		<ScenarioStep
			v-else-if="kind === 'scenario'"
			:activity="activity"
			:lesson="lesson"
			@answered="load"
			@next="next"
		/>
	</div>
</template>

<script setup lang="ts">
import { computed, onMounted, provide, reactive, ref } from 'vue'
import { useFrappe } from '@/data'
import TeachStep from '@/components/AI/steps/TeachStep.vue'
import RolePlayStep from '@/components/AI/steps/RolePlayStep.vue'
import ScenarioStep from '@/components/AI/steps/ScenarioStep.vue'
import CourseFinish from '@/components/Courses/CourseFinish.vue'
import type { AIBlockKind } from '@/utils/aiLessonBlock'
import { sourceLinkFor } from '@/utils/lessonChat'

const { call } = useFrappe()

const props = defineProps<{
	kind: AIBlockKind
	lesson: string
	course: string
	stepLabel?: () => string
}>()

const ACTIVITY_TYPES: Record<string, string> = {
	lumi: 'Lesson',
	roleplay: 'Role-play',
	scenario: 'Scenario',
}

const state = reactive<{ data: Record<string, any> | null; error: string }>({
	data: null,
	error: '',
})

const load = async () => {
	if (props.kind === 'finish') return
	try {
		state.data = (
			await call.post('lms.lms.ai.api.ai_lesson_state', {
				lesson: props.lesson,
			})
		).message
		state.error = ''
	} catch (err) {
		state.error =
			(err as { messages?: string[] }).messages?.[0] ||
			__('This part of the lesson could not load.')
	}
}

// What a step reads: the lesson's one activity.
const activity = computed(() => ({
	index: 0,
	activity_type: ACTIVITY_TYPES[props.kind],
	title: state.data?.title,
	content: state.data?.content || {},
	evidence: state.data?.evidence,
	done: state.data?.done,
	// An unfinished conversation with Lumi left a short while ago, to open again.
	resume: state.data?.resume_session || null,
}))

// A citation in Lumi's reply opens the course's document it names, on a compliance course only.
provide('sourceLink', (source: string) =>
	sourceLinkFor(props.course, state.data?.documents || [])(source)
)
provide(
	'showCitations',
	computed(() => Boolean(state.data?.cite_sources))
)

const next = () => window.dispatchEvent(new CustomEvent('lms:lesson-next'))

onMounted(load)
</script>
