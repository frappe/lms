import { computed, effectScope, ref, watch, watchEffect } from 'vue'
import { useRoute } from 'vue-router'
import { useFrappeGetCall } from '@/data'

type Examples = {
	course: string | null
	batch: string | null
	has_own_course: boolean
}

// One call per page load, shared by every page that marks the examples.
const createExamples = () => {
	const wanted = ref<boolean>(false)
	const call = useFrappeGetCall<{ message: Examples }>(() =>
		wanted.value ? 'lms.lms.ai.api.example_content' : null
	)
	return { wanted, call }
}
let examples: ReturnType<typeof createExamples> | null = null

/** The example course and batch setup made, and whether the page on screen belongs to one. Only
 * people who build courses ask; for anyone else nothing is an example. */
export function useExamples(canBuild: () => boolean) {
	const route = useRoute()
	examples ??= effectScope(true).run(createExamples)!
	const { wanted, call } = examples
	const data = computed(() => call.data.value?.message)
	// The user loads after the first pages mount, so ask once they turn out to build courses.
	watchEffect(() => {
		if (canBuild()) wanted.value = true
	})

	const course = computed(() => (canBuild() ? data.value?.course : null))
	const batch = computed(() => (canBuild() ? data.value?.batch : null))
	const onExample = computed(
		() =>
			Boolean(course.value && route.params.courseName === course.value) ||
			Boolean(batch.value && route.params.batchName === batch.value)
	)
	// Making a course of their own happens elsewhere, so ask again on each visit to an example.
	watch(onExample, (now) => now && wanted.value && call.mutate())
	const onExampleBatch = computed(() =>
		Boolean(batch.value && route.params.batchName === batch.value)
	)
	const hasOwnCourse = computed(() => Boolean(data.value?.has_own_course))
	const isExampleCourse = (name?: string) =>
		Boolean(name && course.value === name)
	const isExampleBatch = (name?: string) =>
		Boolean(name && batch.value === name)
	return {
		course,
		batch,
		onExample,
		onExampleBatch,
		hasOwnCourse,
		isExampleCourse,
		isExampleBatch,
	}
}
