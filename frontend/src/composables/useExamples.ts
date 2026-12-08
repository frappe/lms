import { computed, watch, watchEffect } from 'vue'
import { createResource } from 'frappe-ui'
import { useRoute } from 'vue-router'

type Examples = {
	course: string | null
	batch: string | null
	has_own_course: boolean
}

// One call per page load, shared by every page that marks the examples.
let examples: {
	data: Examples | null
	fetch: () => void
	fetched: boolean
	loading: boolean
} | null = null

/** The example course and batch setup made, and whether the page on screen belongs to one. Only
 * people who build courses ask; for anyone else nothing is an example. */
export function useExamples(canBuild: () => boolean) {
	const route = useRoute()
	if (!examples) {
		examples = createResource({
			url: 'lms.lms.ai.api.example_content',
			method: 'GET',
		})
	}
	const resource = examples
	// The user loads after the first pages mount, so ask once they turn out to build courses.
	watchEffect(() => {
		if (canBuild() && !resource.fetched && !resource.loading) resource.fetch()
	})

	const course = computed(() => (canBuild() ? resource.data?.course : null))
	const batch = computed(() => (canBuild() ? resource.data?.batch : null))
	const onExample = computed(
		() =>
			Boolean(course.value && route.params.courseName === course.value) ||
			Boolean(batch.value && route.params.batchName === batch.value)
	)
	// Making a course of their own happens elsewhere, so ask again on each visit to an example.
	watch(onExample, (now) => now && resource.fetched && resource.fetch())
	const onExampleBatch = computed(() =>
		Boolean(batch.value && route.params.batchName === batch.value)
	)
	const hasOwnCourse = computed(() => Boolean(resource.data?.has_own_course))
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
