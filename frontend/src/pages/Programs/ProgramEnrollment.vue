<template>
	<FormShell
		:title="title"
		size="2xl"
		:loading="!refusal && loadingProgram"
		:message="refusal"
		@close="close"
	>
		<template #loading>
			<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
			<CardGridSkeleton
				heading
				:count="2"
				columns="@2xl:grid-cols-2 @4xl:grid-cols-3"
			/>
		</template>
		<template #default>
			<div
				v-if="details"
				data-testid="program-enrollment-summary"
				class="text-base text-ink-gray-9"
			>
				<div class="bg-surface-blue-2 text-ink-blue-5 p-2 rounded-5 leading-5">
					<span>
						{{
							__('This program consists of {0} courses').format(
								details.courses.length
							)
						}}
					</span>
					<span v-if="details.enforce_course_order">
						{{
							__(
								' designed as a structured learning path to guide your progress. Courses in this program must be taken in order, and each course will unlock as you complete the previous one. '
							)
						}}
					</span>
					<span v-else>
						{{
							__(
								' designed as a learning path to guide your progress. You may take the courses in any order that suits you. '
							)
						}}
					</span>
					<span>
						{{ __('Are you sure you want to enroll?') }}
					</span>
				</div>

				<div class="mt-5">
					<div class="text-sm-semibold text-ink-gray-6">
						{{ __('Courses in this Program') }}
					</div>
					<div
						class="grid grid-cols-1 @2xl:grid-cols-2 @4xl:grid-cols-3 gap-4 mt-2"
					>
						<div
							v-for="course in details.courses"
							:key="course.name"
							class="flex flex-col border border-outline-gray-2 p-2 rounded-5 h-full"
						>
							<div class="font-semibold text-ink-gray-9 leading-5 mb-2">
								{{ course.title }}
							</div>

							<div
								class="flex items-center gap-x-5 text-sm text-ink-gray-6 mb-8"
							>
								<Tooltip :text="__('Lessons')">
									<span class="flex items-center gap-x-1">
										<span class="lucide-book-open size-3" />
										<span>{{ __('{0} lessons').format(course.lessons) }}</span>
									</span>
								</Tooltip>

								<Tooltip :text="__('Enrolled Students')">
									<span class="flex items-center gap-x-1">
										<span class="lucide-user size-3" />
										<span>{{
											__('{0} students').format(course.enrollments)
										}}</span>
									</span>
								</Tooltip>
							</div>

							<div class="flex items-center gap-x-2.5 mt-auto">
								<UserAvatar :user="course.instructors[0]" />
								<span class="text-ink-gray-9">
									{{ course.instructors[0].full_name }}
								</span>
							</div>
						</div>
					</div>
				</div>
			</div>
		</template>
		<template #actions>
			<HeaderButton
				data-testid="program-enrollment-confirm"
				:label="__('Save')"
				variant="solid"
				:loading="enrolling"
				@click="enrollInProgram()"
			/>
		</template>
	</FormShell>
</template>
<script setup lang="ts">
import { toast, Tooltip, usePageMeta } from 'frappe-ui'
import { useFrappeGetCall, useFrappePostCall, useFrappeMutation } from '@/data'
import type { FrappeError } from '@/data'
import { computed, inject, onBeforeUnmount, watch } from 'vue'
import FormShell from '@/components/FormShell.vue'
import UserAvatar from '@/components/UserAvatar.vue'
import CardGridSkeleton from '@/components/Skeletons/CardGridSkeleton.vue'
import { useLoadingAnnouncement } from '@/utils/a11y'
import HeaderButton from '@/components/HeaderButton.vue'
import { useFormRoute } from '@/composables/useFormRoute'
import { sessionStore } from '@/stores/session'

import type { SessionUser } from '@/types'

const props = defineProps<{
	programName: string
}>()

const user = inject<SessionUser>('$user')!
// Cast because Window carries no read_only_mode declaration; same shape as
// AssignmentForm.vue:108-110.
const readOnlyMode = (window as Window & { read_only_mode?: boolean })
	.read_only_mode

// The route is a child of Programs, so the list behind this page is never
// unmounted and its tab selection survives a close on its own — no query
// param needed to carry `currentTab` the way the batch forms carry a hash.
const parent = { name: 'Programs' }
const { close, saveAndReplace } = useFormRoute(parent)

const title = __('Enrollment for Program {0}').format(props.programName)

const { brand } = sessionStore()
// usePageMeta never restores on unmount, and the Programs list behind this
// dialog stays mounted, so closing would leave this title on the list.
const listTitle = document.title
usePageMeta(() => ({ title, icon: brand.favicon }))
onBeforeUnmount(() => {
	if (document.title === title) document.title = listTitle
})

// Programs.vue keys its outlet on the program name, so a different program is a
// different component instance.
const program = useFrappeGetCall(
	'lms.lms.doctype.lms_program.lms_program.get_program_details',
	{ program_name: props.programName }
)
const details = computed(() => program.data.value?.message)

const loadingProgram = computed(() => !details.value && !program.error.value)

const programPage = {
	name: 'ProgramDetail',
	params: { programName: props.programName },
}

// A member has nothing to confirm: they go on to the program.
watch(
	() => details.value?.is_member,
	(isMember) => {
		if (isMember) saveAndReplace(programPage)
	},
	{ immediate: true }
)

// The region lives in the loading slot, so only the start is worth saying.
const loadingAnnouncement = useLoadingAnnouncement(
	() => loadingProgram.value,
	() => ''
)

// There was no v-if on the card that opened this — StudentPrograms only ever
// showed it under the "Published" tab, and that split is made server-side. So
// the gate a URL bypasses is the fetch's own: get_program_details throws for a
// guest when guest access is off, and for an unpublished program the viewer is
// not a member of.
//
// UX gate, not an authorization boundary — LMSProgram.enroll_member is.
const refusal = computed(() => {
	if (readOnlyMode) return __('This site is in read-only mode.')
	if (!user.data) return __('Please log in to enroll in this program.')
	if (program.error.value)
		return (
			program.error.value.messages?.[0] ||
			__('You are not authorized to enroll in this program.')
		)
	return ''
})

const { call: enroll, loading: enrolling } = useFrappePostCall(
	'lms.lms.doctype.lms_program.lms_program.enroll_in_program'
)

const enrollMutation = useFrappeMutation({ run: enroll })

const enrollInProgram = () => {
	if (refusal.value || enrolling.value) return
	enrollMutation.run(
		{ program: props.programName },
		{
			onSuccess() {
				toast.success(__('Successfully enrolled in program'))
				// replace, not push: enrolling moves the student onward to the
				// program, and Back from there should reach the list rather than a
				// confirmation page for a program they have already joined.
				saveAndReplace(programPage)
			},
			onError(err: FrappeError) {
				toast.error(
					__('Failed to enroll in program: {0}').format(err.messages?.[0] ?? '')
				)
			},
		}
	)
}
</script>
