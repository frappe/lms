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
			class="-mx-5 flex h-[calc(100dvh-var(--sticky-stack-h))] min-h-[520px] flex-col overflow-hidden border-b border-outline-gray-1"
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
			class="flex flex-col"
			:class="
				roleplayStage === 'brief'
					? ''
					: 'h-[72vh] min-h-[520px] overflow-hidden rounded-7 border border-outline-gray-1'
			"
		>
			<RolePlayStep
				class="min-h-0 flex-1"
				:activity="activity"
				:lesson="lesson"
				@stage="(stage: string) => (roleplayStage = stage)"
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
import { call } from 'frappe-ui'
import TeachStep from '@/components/AI/steps/TeachStep.vue'
import RolePlayStep from '@/components/AI/steps/RolePlayStep.vue'
import ScenarioStep from '@/components/AI/steps/ScenarioStep.vue'
import CourseFinish from '@/components/Courses/CourseFinish.vue'
import type { AIBlockKind } from '@/utils/aiLessonBlock'
import { sourceLinkFor } from '@/utils/lessonChat'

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

// What a step reads: the lesson's one activity.
const activity = computed(() => ({
	index: 0,
	activity_type: ACTIVITY_TYPES[props.kind],
	title: state.data?.title,
	content: state.data?.content || {},
	evidence: state.data?.evidence,
	done: state.data?.done,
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
