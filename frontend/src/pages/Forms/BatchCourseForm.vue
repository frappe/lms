<template>
	<FormShell
		:title="__('Add Course')"
		size="lg"
		:message="refusal"
		@close="close"
	>
		<template #default>
			<div data-testid="batch-course-fields" class="flex flex-col gap-4">
				<Link
					doctype="LMS Course"
					v-model="course"
					:label="__('Course')"
					:required="true"
					:filters="{ published: 1 }"
					variant="outline"
					:onCreate="openNewCourse"
				/>
			</div>
		</template>
		<template #actions>
			<HeaderButton
				:label="__('Add')"
				variant="solid"
				:loading="inserting"
				@click="submit"
			/>
		</template>
	</FormShell>
</template>

<script setup>
import { computed, ref } from 'vue'
import { toast } from 'frappe-ui'
import { useFrappePostCall, useFrappeCache, useFrappeMutation } from '@/data'
import { useRoute, useRouter } from 'vue-router'
import Link from '@/components/Controls/Link.vue'
import FormShell from '@/components/FormShell.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import {
	batchRouteLocation,
	useBatchDetails,
} from '@/composables/useBatchForms'
import { useFormRoute } from '@/composables/useFormRoute'
import { resourceErrorMessage } from '@/utils/resource'

const props = defineProps({
	batchName: {
		type: String,
		required: true,
	},
})

const batch = useBatchDetails(() => props.batchName)
const route = useRoute()
const router = useRouter()
const readOnlyMode = window.read_only_mode

const course = ref(null)

// The tab hash is carried through close(), same as the other batch forms: a
// close that dropped it lands on the bare path and resets the page to tab 0.
const { close, saveAndReplace } = useFormRoute(
	batchRouteLocation('BatchDetail', props.batchName, route.hash)
)

// A URL does not go through a button, so the page has to say no by itself.
//
// UX gate, not an authorization boundary — the server-side permission check on
// Batch Course is.
const refusal = computed(() => {
	if (readOnlyMode) return __('This site is in read-only mode.')
	if (batch.data && !batch.data.can_change_instructors) {
		return __('You do not have permission to add courses to this batch.')
	}
	return ''
})

const { call: insertCourse, loading: inserting } = useFrappePostCall(
	'frappe.client.insert'
)
const cache = useFrappeCache()

// The list this page inserted into lives on the tab behind it.
const reloadBatchCourses = () =>
	cache.invalidate(['lms.lms.batches.details.get_batch_courses'])

// Link calls this with one argument unless it is in `inlineCreate` mode, which
// this field is not — it closes its own dropdown first, so there is no second
// close callback to invoke here.
const openNewCourse = () => {
	router.push({ name: 'NewCourse' })
}

// useFrappeMutation: a throw from onSuccess is not toasted as a failed insert.
const insertCourseMutation = useFrappeMutation({ run: insertCourse })

const submit = () => {
	if (refusal.value || inserting.value) return
	return insertCourseMutation.run(
		{
			doc: {
				doctype: 'Batch Course',
				course: course.value,
				parent: props.batchName,
				parenttype: 'LMS Batch',
				parentfield: 'courses',
			},
		},
		{
			onSuccess() {
				reloadBatchCourses()
				toast.success(__('Course added to batch successfully'))
				saveAndReplace(
					batchRouteLocation('BatchDetail', props.batchName, route.hash)
				)
			},
			onError(err) {
				toast.error(resourceErrorMessage(err))
			},
		}
	)
}
</script>
