<template>
	<FormShell :title="formTitle" size="lg" :message="refusal" @close="close">
		<template #default>
			<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
			<FormSkeleton v-if="isAssignmentPending" :switches="1" box="h-56" />
			<LoadError
				v-else-if="loadError"
				:error="loadError"
				@retry="assignmentDoc.mutate()"
			/>
			<fieldset
				v-else
				:disabled="!canEdit"
				data-testid="assignment-fields"
				class="m-0 min-w-0 space-y-4 border-0 p-0 text-base"
			>
				<p
					v-if="canWrite === false"
					data-testid="assignment-read-only-note"
					class="text-ink-gray-6"
				>
					{{ __('Only the authors of this assignment can edit it.') }}
				</p>
				<FormControl
					v-model="assignment.title"
					:label="__('Title')"
					:required="true"
				/>
				<FormControl
					v-model="assignment.type"
					type="select"
					:options="assignmentOptions"
					:label="__('Submission Type')"
					:required="true"
				/>
				<Link
					v-model="assignment.course"
					:label="__('Course')"
					doctype="LMS Course"
					placeholder=" "
				/>
				<BooleanSwitch
					v-model="assignment.enable_scheduling"
					size="sm"
					:label="__('Enable Scheduling')"
					:description="
						__('Restrict when learners can submit this assignment.')
					"
				/>
				<FormControl
					v-if="assignment.enable_scheduling"
					type="datetime-local"
					:model-value="toDatetimeLocal(assignment.schedule_start)"
					@update:model-value="
						(val) => (assignment.schedule_start = fromDatetimeLocal(val))
					"
					:label="__('Schedule Start')"
					:required="true"
				/>
				<FormControl
					v-if="assignment.enable_scheduling"
					type="datetime-local"
					:model-value="toDatetimeLocal(assignment.schedule_end)"
					@update:model-value="
						(val) => (assignment.schedule_end = fromDatetimeLocal(val))
					"
					:label="__('Schedule End')"
					:description="
						__(
							'Optional. Leave empty to keep the assignment open after it starts.'
						)
					"
				/>
				<div
					role="group"
					:aria-labelledby="questionLabelId"
					class="space-y-1.5"
				>
					<InputLabel
						:id="questionLabelId"
						data-testid="assignment-question-label"
						:label="__('Question')"
						:required="true"
					/>
					<RichTextEditor
						:ariaLabelledby="questionLabelId"
						:ariaRequired="true"
						:content="assignment.question"
						@change="(val: string) => (assignment.question = val)"
						:editable="canEdit"
						:fixedMenu="true"
						minHeight="10rem"
						maxHeight="18rem"
					/>
				</div>
			</fieldset>
		</template>
		<template #actions>
			<HeaderButton
				v-if="assignmentID !== 'new' && !loadError"
				:route="{
					name: 'AssignmentSubmissions',
					query: { assignment: assignmentID },
				}"
				:label="__('Check Submissions')"
				icon="lucide-clipboard-list"
			/>
			<AssessmentShare
				v-if="assignmentID !== 'new' && !loadError"
				doctype="LMS Assignment"
				:name="assignmentID"
				:title="assignment.title"
			/>
			<HeaderButton
				v-if="canEdit"
				data-testid="assignment-save"
				:label="isNew ? __('Create') : __('Save')"
				variant="solid"
				:loading="saving"
				@click="saveAssignment"
			/>
		</template>
	</FormShell>
</template>
<script setup lang="ts">
import { FormControl, toast } from 'frappe-ui'
import { computed, inject, reactive, useId, watch } from 'vue'
import { sanitizeOnWrite } from '@/utils/sanitizeOnWrite'
import FormShell from '@/components/FormShell.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import AssessmentShare from '@/components/Assessment/AssessmentShare.vue'
import BooleanSwitch from '@/components/Controls/BooleanSwitch.vue'
import { useFormRoute } from '@/composables/useFormRoute'
import Link from '@/components/Controls/Link.vue'
import RichTextEditor from '@/components/RichTextEditor.vue'
import FormSkeleton from '@/components/Skeletons/FormSkeleton.vue'
import LoadError from '@/components/LoadError.vue'
import { firstLoadError } from '@/utils/loadError'
import { useLoadingAnnouncement } from '@/utils/a11y'
import { InputLabel } from 'frappe-ui/experimental'
import { resourceErrorMessage } from '@/utils/resource'
import { toDatetimeLocal, fromDatetimeLocal } from '@/utils/schedule'
import { useCan } from '@/data/can'
import { useFrappeGetDoc, useFrappePostCall, useFrappeMutation } from '@/data'
import type { FrappeError } from '@/data'

const questionLabelId = useId()

const props = withDefaults(defineProps<{ assignmentID?: string }>(), {
	assignmentID: 'new',
})

// The list page owns the count and the filtered query, so it — not this form —
// decides how to refetch after a create.
const emit = defineEmits<{ created: [] }>()

const user = inject<any>('$user')
const { close, saveAndReplace } = useFormRoute({ name: 'Assignments' })

const isNew = computed(() => props.assignmentID === 'new')

// Placing an assignment grants use only, so a non-author opens it read-only.
const { data: canWrite } = useCan('LMS Assignment', 'write', () =>
	isNew.value ? undefined : props.assignmentID
)
const canEdit = computed(() => canWrite.value === true)

const formTitle = computed(() =>
	isNew.value ? __('New Assignment') : __('Edit Assignment')
)

// Copied off the two places Assignments.vue gates this form today: the page
// guard at :104-106 (moderators and instructors only) and `readOnlyMode`, which
// hides the Create button (:19) and swallows the row click (:178). A URL goes
// through neither. This is a UX gate, not an authorization boundary — the
// server-side DocPerms on LMS Assignment are.
const canManageAssignments = computed<boolean>(() => {
	// Cast because Window carries no read_only_mode declaration.
	if ((window as Window & { read_only_mode?: boolean }).read_only_mode)
		return false
	return Boolean(user.data?.can_author_assessments)
})

const refusal = computed(() =>
	canManageAssignments.value
		? null
		: __('You are not permitted to manage assignments.')
)

interface AssignmentFields {
	title: string
	type: string
	question: string
	course: string
	enable_scheduling: number
	schedule_start: string | null
	schedule_end: string | null
}

const assignment = reactive<AssignmentFields>({
	title: '',
	type: '',
	question: '',
	course: '',
	enable_scheduling: 0,
	schedule_start: null,
	schedule_end: null,
})

// C4: edit mode used to copy its values out of the parent list's in-memory
// array, which is empty when someone lands here by link or reload — the form
// then rendered blank and a Save would have written those blanks back. Fetch
// the record ourselves instead. In create mode there is no record to fetch.
const editingName = props.assignmentID !== 'new' ? props.assignmentID : null
const reportError = (err: FrappeError | string) => {
	toast.error(resourceErrorMessage(err, __('Error')))
	console.error(err)
}
const assignmentDoc = useFrappeGetDoc<AssignmentFields>(
	'LMS Assignment',
	editingName,
	undefined,
	{ onError: reportError }
)

const isAssignmentPending = computed(
	() => assignmentDoc.isValidating.value && !assignmentDoc.data.value
)

const loadError = computed(() =>
	firstLoadError({
		data: assignmentDoc.data.value,
		error: assignmentDoc.error.value,
	})
)

const loadingAnnouncement = useLoadingAnnouncement(
	() => isAssignmentPending.value,
	() => (assignmentDoc.data.value ? __('Assignment loaded') : '')
)

// Immediate, because a record visited this session is already cached.
watch(
	assignmentDoc.data,
	(doc) => {
		if (!doc) return
		assignment.title = doc.title
		assignment.type = doc.type
		assignment.question = doc.question
		assignment.course = doc.course || ''
		assignment.enable_scheduling = doc.enable_scheduling ? 1 : 0
		assignment.schedule_start = doc.schedule_start || null
		assignment.schedule_end = doc.schedule_end || null
	},
	{ immediate: true }
)

const { call: insertAssignment, loading: inserting } = useFrappePostCall(
	'frappe.client.insert'
)
const { call: setAssignment, loading: updating } = useFrappePostCall(
	'frappe.client.set_value'
)
const insertAssignmentMutation = useFrappeMutation({
	run: insertAssignment,
	refreshes: [['list', 'LMS Assignment']],
})

const createAssignment = (): void => {
	const doc = { doctype: 'LMS Assignment', ...assignment }
	insertAssignmentMutation.run(
		{ doc },
		{
			onSuccess() {
				toast.success(__('Assignment created successfully'))
				emit('created')
				// replace, not push: the form entry is consumed so Back reaches the list
				// rather than a stale, already-saved form.
				saveAndReplace({ name: 'Assignments' })
			},
			onError: reportError,
		}
	)
}

const saving = computed<boolean>(() => inserting.value || updating.value)

// An image-only question has no text but is not empty.
const hasContent = (html: string): boolean =>
	html.replace(/<[^>]*>/g, '').trim().length > 0 || /<img\b/i.test(html)

const missingRequiredField = (): string | undefined => {
	const required: [string, boolean][] = [
		[__('Title'), Boolean(assignment.title)],
		[__('Submission Type'), Boolean(assignment.type)],
		[__('Question'), hasContent(assignment.question)],
	]
	return required.find(([, filled]) => !filled)?.[0]
}

const validateSchedule = (): boolean => {
	if (!assignment.enable_scheduling) {
		assignment.schedule_start = null
		assignment.schedule_end = null
		return true
	}
	if (!assignment.schedule_start) {
		toast.error(__('Schedule Start is required when scheduling is enabled.'))
		return false
	}
	if (
		assignment.schedule_end &&
		new Date(assignment.schedule_end) <= new Date(assignment.schedule_start)
	) {
		toast.error(__('Schedule End must be after Schedule Start.'))
		return false
	}
	return true
}

const validateFields = (): boolean => {
	assignment.title = sanitizeOnWrite(assignment.title.trim())
	assignment.question = sanitizeOnWrite(assignment.question)
	const missing = missingRequiredField()
	if (missing) {
		toast.error(__('Add a {0} before saving.').format(missing))
		return false
	}
	return validateSchedule()
}

// The list stays mounted under this form, so its rows and this doc refetch.
const setAssignmentMutation = useFrappeMutation({
	run: setAssignment,
	refreshes: [
		['list', 'LMS Assignment'],
		['doc', 'LMS Assignment'],
	],
})

const updateAssignment = (): void => {
	if (!editingName || !assignmentDoc.data.value) return
	const fieldname = { ...assignment }
	setAssignmentMutation.run(
		{
			doctype: 'LMS Assignment',
			name: editingName,
			fieldname,
		},
		{
			onSuccess() {
				toast.success(__('Assignment updated successfully'))
				saveAndReplace({ name: 'Assignments' })
			},
			onError: reportError,
		}
	)
}

const saveAssignment = (): void => {
	if (saving.value) return
	if (!canManageAssignments.value || !canEdit.value) return
	if (!validateFields()) return
	if (isNew.value) createAssignment()
	else updateAssignment()
}

const assignmentOptions = computed(() => {
	return [
		{ label: __('PDF'), value: 'PDF' },
		{ label: __('Video'), value: 'Video' },
		{ label: __('Image'), value: 'Image' },
		{ label: __('Document'), value: 'Document' },
		{ label: __('Audio'), value: 'Audio' },
		{ label: __('Text'), value: 'Text' },
		{ label: __('URL'), value: 'URL' },
	]
})
</script>
