<template>
	<div class="p-5 pb-16">
		<div class="flex flex-col items-start gap-8 @4xl:flex-row">
			<div class="w-full min-w-0 space-y-10 @4xl:w-[70%]">
				<BatchHeading :batch="batch.data" :doc="doc" :form="form" />
				<div class="w-full @4xl:hidden">
					<BatchEnrollCardEditor
						v-if="doc"
						:doc="doc"
						:form="form!"
						:courseCount="courseCount"
						:enrollmentClosed="batch.data.accept_enrollments === false"
						:enrollmentClosesOn="batch.data.enrollment_closes_on"
					/>
					<BatchOverlay v-else :batch="batch" />
				</div>

				<BatchSchedule
					v-if="doc || batch.data.is_student"
					:batchName="batch.data.name"
					:editable="Boolean(doc)"
				/>

				<BatchCourseList
					v-model:draft="draftCourses"
					v-model:count="courseCount"
					:batchName="batch.data.name"
					:editable="Boolean(doc)"
					:hideProgress="Boolean(doc)"
					:studentView="studentView"
					:category="doc?.category ?? batch.data.category"
					:expected="batch.data.courses?.length"
				/>

				<BatchAssessmentList
					v-if="doc"
					v-model:draft="draftAssessments"
					:batchName="batch.data.name"
					:expected="batch.data.assessments?.length"
				/>

				<AboutSection
					:title="__('About this batch')"
					:editable="Boolean(doc)"
					:modelValue="doc ? doc.batch_details : batch.data.batch_details"
					:placeholder="
						__('What learners will do, who it is for and how evaluation works.')
					"
					:missing="form?.isMissing('batch_details')"
					@update:modelValue="(value) => doc && (doc.batch_details = value)"
				/>

				<div
					v-if="batch.data.batch_details_raw"
					v-safe-html:rich="batch.data.batch_details_raw"
					class="batch-description"
				/>
			</div>

			<aside
				class="hidden w-full shrink-0 self-start sticky-below-header @4xl:block @4xl:w-[30%]"
			>
				<BatchEnrollCardEditor
					v-if="doc"
					:doc="doc"
					:form="form!"
					:courseCount="courseCount"
					:enrollmentClosed="batch.data.accept_enrollments === false"
					:enrollmentClosesOn="batch.data.enrollment_closes_on"
				/>
				<BatchOverlay v-else :batch="batch" />
			</aside>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import AboutSection from '@/components/InlineEdit/AboutSection.vue'
import BatchOverlay from '@/pages/Batches/components/BatchOverlay.vue'
import BatchAssessmentList from '@/pages/Batches/components/overview/BatchAssessmentList.vue'
import BatchCourseList from '@/pages/Batches/components/overview/BatchCourseList.vue'
import BatchEnrollCardEditor from '@/pages/Batches/components/overview/BatchEnrollCardEditor.vue'
import BatchHeading from '@/pages/Batches/components/overview/BatchHeading.vue'
import BatchSchedule from '@/pages/Batches/components/overview/BatchSchedule.vue'
import { useStudentView } from '@/composables/useStudentView'
import type { StudentViewMode } from '@/composables/useStudentView'
import { injectBatchForm } from '@/pages/Batches/composables/useBatchForm'
import type { BatchDetails } from '@/types'
import type { BatchDetailsResource } from '@/composables/useBatchForms'

/** The batch page. Instructors edit it in place; learners and previews read it. */
const props = defineProps<{ batch: BatchDetailsResource<BatchDetails> }>()

const form = injectBatchForm()
const isStudentView = useStudentView()
const courseCount = ref(0)

const doc = computed(() =>
	isStudentView.value ? null : form?.doc.value ?? null
)

const studentView = computed<StudentViewMode | null>(() => {
	if (!isStudentView.value) return null
	return props.batch.data.is_student ? 'enrolled' : 'not-enrolled'
})

// Set only on a new batch: its courses and assessments wait for the first save.
const draftCourses = computed({
	get: () => form?.draft?.courses.value,
	set: (names) => form?.draft && (form.draft.courses.value = names ?? []),
})
const draftAssessments = computed({
	get: () => form?.draft?.assessments.value,
	set: (rows) => form?.draft && (form.draft.assessments.value = rows ?? []),
})
</script>
