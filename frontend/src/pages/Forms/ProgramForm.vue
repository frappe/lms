<template>
	<FormShell
		:title="isNew ? __('New Program') : __('Edit Program')"
		size="2xl"
		:loading="!refusal && isPending"
		:message="refusal"
		@close="close"
	>
		<template #loading>
			<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
			<FormSkeleton :fields="1" :switches="2" box="h-48" />
		</template>
		<template #header-action>
			<Badge theme="amber" v-if="dirty">
				{{ __('Not Saved') }}
			</Badge>
		</template>
		<template #default>
			<div data-testid="program-fields" class="text-base">
				<fieldset :disabled="!canEdit" class="space-y-5 pb-5">
					<FormControl
						v-model="program.name"
						:label="__('Title')"
						type="text"
						:required="true"
						@change="dirty = true"
					/>
					<div class="grid grid-cols-1 @2xl:grid-cols-2 gap-5">
						<FormControl
							v-model="program.published"
							:label="__('Published')"
							type="checkbox"
							@change="dirty = true"
						/>
						<FormControl
							v-model="program.enforce_course_order"
							:label="__('Enforce Course Order')"
							type="checkbox"
							@change="dirty = true"
						/>
					</div>
				</fieldset>

				<div class="pb-5">
					<div class="flex items-center justify-between mt-5 mb-4">
						<div class="text-lg-semibold text-ink-gray-9">
							{{ __('Courses') }}
						</div>
						<Button v-if="canEdit" @click="openChildForm('course')">
							<template #prefix>
								<span class="lucide-plus size-4" />
							</template>
							<span>
								{{ __('Add') }}
							</span>
						</Button>
					</div>
					<ListView
						v-if="program.program_courses?.length > 0"
						:columns="courseColumns"
						:rows="program.program_courses"
						:options="{
							selectable: canEdit,
							resizeColumn: true,
							showTooltip: false,
						}"
						:rowKey="'course'"
					>
						<ListHeader
							class="mb-2 grid items-center gap-x-4 rounded-4 bg-surface-gray-2 p-2"
						>
							<ListHeaderItem
								:item="item"
								v-for="item in courseColumns"
								:key="item.key"
							/>
						</ListHeader>
						<ListRows>
							<Draggable
								:list="program.program_courses"
								:item-key="'course'"
								group="items"
								:disabled="!canEdit"
								@end="updateOrder"
								:class="{ 'cursor-move': canEdit }"
							>
								<template #item="{ element: row }">
									<ListRow :row="row" />
								</template>
							</Draggable>
						</ListRows>
						<ListSelectBanner class="lms-select-banner">
							<template #actions="{ unselectAll, selections }">
								<div class="flex gap-2">
									<Button
										variant="ghost"
										:label="__('Delete')"
										@click="remove(selections, unselectAll, 'courses')"
									>
										<template #icon>
											<span class="lucide-trash-2 size-4" />
										</template>
									</Button>
								</div>
							</template>
						</ListSelectBanner>
					</ListView>
					<SectionEmptyState
						v-else
						icon="lucide-book-open"
						:message="
							canEdit
								? __(
										'Add the courses learners take in this program, in the order they should take them.'
								  )
								: __('No courses in this program yet.')
						"
					/>
				</div>

				<div>
					<div class="flex items-center justify-between mt-5 mb-4">
						<div class="text-lg-semibold text-ink-gray-9">
							{{ __('Members') }}
						</div>

						<div class="flex gap-x-2">
							<Button
								v-if="savedMembers.length > 0"
								@click="
									() => {
										showProgressDialog = true
									}
								"
							>
								<template #prefix>
									<span class="lucide-trending-up size-4" />
								</template>
								{{ __('Progress Summary') }}
							</Button>
							<Button v-if="canEdit" @click="openChildForm('member')">
								<template #prefix>
									<span class="lucide-plus size-4" />
								</template>
								{{ __('Add') }}
							</Button>
						</div>
					</div>
					<ResponsiveListView
						docked-banner
						v-if="program.program_members?.length > 0"
						:columns="memberColumns"
						:rows="memberRows"
						row-key="key"
						:options="{ selectable: canEdit }"
					>
						<template #selection-actions="{ unselectAll, selections }">
							<Button
								variant="ghost"
								:label="__('Delete')"
								@click="remove(selections, unselectAll, 'members')"
							>
								<template #icon>
									<span class="lucide-trash-2 size-4" />
								</template>
							</Button>
						</template>
					</ResponsiveListView>
					<SectionEmptyState
						v-else
						icon="lucide-users"
						:message="
							canEdit
								? __(
										'Add the people who should take this program. They get every course in it.'
								  )
								: __('No members in this program yet.')
						"
					/>
				</div>
			</div>
			<Dialog
				v-model:open="showFormDialog"
				:title="
					currentForm == 'course'
						? __('Add Course to Program')
						: __('Enroll Member to Program')
				"
				:actions="[
					{
						label: __('Add'),
						variant: 'solid',
						onClick: ({ close }: { close: () => void }) =>
							currentForm == 'course' ? addCourse(close) : addMember(close),
					},
				]"
			>
				<template #default>
					<div @click.stop>
						<Link
							v-if="currentForm == 'course'"
							v-model="course"
							doctype="LMS Course"
							:label="__('Course')"
						/>

						<Link
							v-if="currentForm == 'member'"
							v-model="member"
							doctype="User"
							query="lms.lms.users.search.search_users"
							:label="__('Program Member')"
							:onCreate="
								(value: string, close: () => void) =>
									openSettings('members', close)
							"
						/>
					</div>
				</template>
			</Dialog>

			<ProgramProgressSummary
				v-model="showProgressDialog"
				:programName="programId"
				:programMembers="savedMembers"
			/>
		</template>
		<template #actions>
			<HeaderButton
				v-if="!isNew && canEdit"
				data-testid="program-delete"
				:label="__('Delete program')"
				icon="lucide-trash-2"
				variant="outline"
				theme="red"
				@click="deleteProgram()"
			/>
			<HeaderButton
				v-if="canEdit"
				data-testid="program-save"
				:label="isNew ? __('Create') : __('Save')"
				variant="solid"
				:loading="saving"
				@click="saveProgram()"
			/>
		</template>
	</FormShell>
</template>
<script setup lang="ts">
import SectionEmptyState from '@/components/SectionEmptyState.vue'
import { Badge, Button, Dialog, dialog, FormControl, toast } from 'frappe-ui'
import {
	useFrappe,
	useFrappeCreateDoc,
	useFrappeDeleteDoc,
	useFrappeGetCall,
	useFrappeGetDoc,
	useFrappeUpdateDoc,
	useFrappeMutation,
} from '@/data'
import type { FrappeError } from '@/data'
import {
	ListSelectBanner,
	ListView,
	ListHeader,
	ListHeaderItem,
	ListRows,
	ListRow,
} from 'frappe-ui/experimental'
import { computed, inject, ref, watch } from 'vue'

import { Program, ProgramCourse, ProgramMember } from '@/types'
import { openSettings } from '@/utils'
import { sanitizeOnWrite } from '@/utils/sanitizeOnWrite'
import FormShell from '@/components/FormShell.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import { useFormRoute } from '@/composables/useFormRoute'
import Link from '@/components/Controls/Link.vue'
import ResponsiveListView from '@/components/ResponsiveListView.vue'
import Draggable from 'vuedraggable'
import ProgramProgressSummary from '@/components/Programs/ProgramProgressSummary.vue'
import FormSkeleton from '@/components/Skeletons/FormSkeleton.vue'
import { useLoadingAnnouncement } from '@/utils/a11y'
import { resourceErrorMessage } from '@/utils/resource'
import { withoutSelectedRows } from '@/utils/programSelection'
import { useCan } from '@/data/can'

const showFormDialog = ref(false)
const currentForm = ref<'course' | 'member'>('course')
const course = ref<string>('')
const member = ref<string>('')
const showProgressDialog = ref(false)
const dirty = ref(false)
const user = inject<any>('$user')

const props = withDefaults(
	defineProps<{
		programName?: string | null
	}>(),
	{
		programName: 'new',
	}
)

// The parent list refetches through its own updatePrograms(), which drives the
// `reloading` flag and the footer count as well (Programs.vue:175-187). A bare
// resource reload from here would skip both and bring back the flash of empty
// state, so signal the parent instead of reaching into its resource.
const emit = defineEmits<{ saved: [] }>()

const { close, saveAndReplace } = useFormRoute({ name: 'Programs' })

// R3: `withDefaults` only fills an *undefined* prop, so the `null` this form
// used to be handed by the parent (Programs.vue's `currentProgram` ref) slipped
// straight through and every `=== 'new'` comparison below took the EDIT branch
// before a program had been chosen. The route param is always a string now, but
// the sentinel is still normalised in exactly one place rather than eight.
const programId = computed(() => props.programName || 'new')
const isNew = computed(() => programId.value === 'new')

// Copied from Programs.vue:268-275, which gates both the Create button and the
// card that opens an existing program. A URL goes through neither. This is a UX
// gate, not an authorization boundary — the server's DocPerms on LMS Program
// are; this only spares an unentitled user a form that could never save.
const canManageProgram = computed(() => {
	// Cast because Window has no read_only_mode declaration.
	if ((window as Window & { read_only_mode?: boolean }).read_only_mode)
		return false
	return Boolean(user.data?.can_create_program)
})

// The server lets only a program's authors read its document, members included.
const { data: canWrite, error: accessError } = useCan(
	'LMS Program',
	'write',
	() => (isNew.value ? undefined : programId.value)
)
const canEdit = computed(() => canWrite.value === true)

const refusal = computed(() => {
	if (!canManageProgram.value)
		return __('You are not permitted to manage programs.')
	if (!isNew.value && canWrite.value === false)
		return __('Only the authors of this program can edit it.')
	if (accessError.value) return resourceErrorMessage(accessError.value)
	return null
})

const program = ref<Program>({
	name: '',
	title: '',
	published: false,
	enforce_course_order: false,
	program_courses: [],
	program_members: [],
})

// The parent list refetches on `saved`, so saving needs no list of its own.
const { call } = useFrappe()
const { createDoc, loading: creating } = useFrappeCreateDoc<Program>()
const { updateDoc, loading: updating } = useFrappeUpdateDoc<Program>()
const { deleteDoc } = useFrappeDeleteDoc()

// C4: edit mode used to be seeded from the parent's in-memory array. On a cold
// deep link that array is empty, so the form rendered as if the program had no
// title and no child rows — and a Save from that state posted the emptiness
// back over the real record. Fetch our own document instead.
const programDoc = useFrappeGetDoc<Program>(
	'LMS Program',
	() => (isNew.value || !canEdit.value ? null : programId.value),
	undefined,
	{
		onError(err: FrappeError) {
			toast.warning(resourceErrorMessage(err, __('Error')))
		},
	}
)

// A child doctype is listed through get_list with its parent, as before (POST).
const programCourses = useFrappeGetCall<{ message: ProgramCourse[] }>(
	() => (isNew.value || !canEdit.value ? null : 'frappe.client.get_list'),
	() => ({
		doctype: 'LMS Program Course',
		parent: 'LMS Program',
		fields: ['course', 'course_title', 'name', 'idx'],
		filters: {
			parent: programId.value,
			parenttype: 'LMS Program',
			parentfield: 'program_courses',
		},
		order_by: 'idx',
		limit_page_length: 99999,
	}),
	undefined,
	undefined,
	'POST'
)

// Copies: reordering rewrites each row's idx, and the fetched rows are cached.
watch(
	() => programCourses.data.value?.message,
	(rows) => {
		if (rows) program.value.program_courses = rows.map((row) => ({ ...row }))
	},
	{ immediate: true }
)

// Both halves of an existing program land before its fields show, so a Save
// can never post a half-loaded program back.
const isPending = computed(() => {
	if (isNew.value) return false
	const docPending = !programDoc.data.value && !programDoc.error.value
	return docPending || programCourses.isLoading.value
})

const loadingAnnouncement = useLoadingAnnouncement(
	() => isPending.value,
	() => ''
)

// Members come from the doc: the child list API drops permlevel-1 fields.
const savedMembers = computed<ProgramMember[]>(() =>
	[...(programDoc.data.value?.program_members ?? [])].sort((a, b) =>
		String(b.creation).localeCompare(String(a.creation))
	)
)

// The scalar fields and the members. Courses belong to their list resource
// above, whose response can land either side of this one.
const applyDoc = (doc: Program) => {
	program.value.name = doc.name
	program.value.title = doc.title
	program.value.published = Boolean(doc.published)
	program.value.enforce_course_order = Boolean(doc.enforce_course_order)
	program.value.program_members = savedMembers.value
	dirty.value = false
}

watch(
	() => programDoc.data.value,
	(doc) => {
		if (doc) applyDoc(doc)
	},
	{ immediate: true }
)

const validateTitle = () => {
	program.value.name = sanitizeOnWrite(program.value.name.trim())
}

const saving = computed(() => creating.value || updating.value)

const saveProgram = () => {
	if (!canManageProgram.value || !canEdit.value || saving.value) return
	validateTitle()
	if (isNew.value) createNewProgram()
	else updateProgram()
}

// Saving navigates onward by REPLACING, so the entry this form was opened on is
// consumed and Back reaches the list rather than a stale form.
const afterSave = () => {
	emit('saved')
	saveAndReplace({ name: 'Programs' })
}

// Every read of programs but one document: the list, a program's details, and what
// learners and the sidebar are shown.
const programReads = [
	['lms.lms.doctype.lms_program.lms_program.get_program_list'],
	['lms.lms.doctype.lms_program.lms_program.get_programs'],
	['lms.lms.doctype.lms_program.lms_program.get_program_details'],
]

const createDocMutation = useFrappeMutation({
	run: (program: Program) => createDoc('LMS Program', program),
	refreshes: programReads,
})

const createNewProgram = () => {
	createDocMutation.run(
		{
			...program.value,
			title: program.value.name,
		},
		{
			onSuccess() {
				dirty.value = false
				toast.success(__('Program created successfully'))
				afterSave()
			},
			onError(err: FrappeError) {
				toast.warning(resourceErrorMessage(err, __('Error')))
			},
		}
	)
}

// A program's name is its title, so a new title renames the record.
const renameProgram = async () => {
	if (program.value.name === programId.value) return
	await call.post('frappe.model.rename_doc.update_document_title', {
		doctype: 'LMS Program',
		docname: programId.value,
		name: program.value.name,
	})
}

// Saving replaces every member row, so start from the rows as they are now:
// learners may have joined, or made progress, since the form was opened.
const currentMembers = async (): Promise<ProgramMember[]> => {
	const { message: latest } = await call.post<{ message: Program }>(
		'frappe.client.get',
		{ doctype: 'LMS Program', name: programId.value }
	)
	const loaded = new Set(savedMembers.value.map((row) => row.name))
	const kept = new Set(program.value.program_members.map((row) => row.name))
	return [
		...latest.program_members.filter(
			(row) => kept.has(row.name) || !loaded.has(row.name)
		),
		...program.value.program_members.filter((row) => !row.name),
	]
}

// The rename is part of the save, so the reads refresh once it has landed.
const updateDocMutation = useFrappeMutation({
	run: async (program: Partial<Program>) => {
		const saved = await updateDoc('LMS Program', programId.value, program)
		await renameProgram()
		return saved
	},
	refreshes: () => [...programReads, ['doc', 'LMS Program', programId.value]],
})

const updateProgram = async () => {
	let program_members: ProgramMember[]
	try {
		program_members = await currentMembers()
	} catch (err) {
		toast.warning(resourceErrorMessage(err as FrappeError, __('Error')))
		return
	}
	updateDocMutation.run(
		{
			// Spread first: the Title input edits `program.value.name`, and the
			// row to save is still named what it was. renameProgram renames it.
			...program.value,
			program_members,
			name: programId.value,
		},
		{
			onSuccess() {
				dirty.value = false
				toast.success(__('Program updated successfully'))
				afterSave()
			},
			onError(err: FrappeError) {
				toast.warning(resourceErrorMessage(err, __('Error')))
			},
		}
	)
}

const openChildForm = (formType: 'course' | 'member') => {
	currentForm.value = formType
	showFormDialog.value = true
	if (formType === 'course') {
		course.value = ''
	} else {
		member.value = ''
	}
}

const addCourse = (close: () => void) => {
	if (!course.value) {
		toast.warning(__('Please select a course'))
		return
	}

	const existingCourse = program.value.program_courses.find(
		(c: any) => c.course === course.value
	)
	if (!existingCourse) {
		program.value.program_courses.push({
			course: course.value,
			idx: program.value.program_courses.length + 1,
		} as ProgramCourse)
		if (!isNew.value) {
			dirty.value = true
		}
		close()
		toast.success(__('Course added to program successfully'))
	} else {
		toast.warning(__('Course already added to program'))
	}
}

const addMember = async (close: () => void) => {
	const picked = member.value
	if (!picked) {
		toast.warning(__('Please select a member'))
		return
	}

	// The picker holds a username; the server maps it to the user and rejects a duplicate.
	const existingMember = program.value.program_members.find(
		(m: ProgramMember) => m.member_username === picked
	)
	if (!existingMember) {
		program.value.program_members.push({
			member_username: picked,
			full_name: picked,
		} as ProgramMember)
		if (!isNew.value) {
			dirty.value = true
		}
		close()
		toast.success(__('Member added to program successfully'))
	} else {
		toast.warning(__('Member already added to program'))
	}
}

const updateOrder = (e: { oldIndex: number; newIndex: number }) => {
	if (e.oldIndex === e.newIndex) return
	// vuedraggable updates the bound array before emitting `end`.
	program.value.program_courses.forEach((course, index) => {
		course.idx = index + 1
	})
	dirty.value = true
}

const remove = (
	selections: string[],
	unselectAll: () => void,
	type: string
) => {
	const selectionsArray = Array.from(selections)
	if (type === 'courses') {
		program.value.program_courses = withoutSelectedRows(
			program.value.program_courses,
			selectionsArray,
			['name', 'course']
		)
	} else {
		program.value.program_members = withoutSelectedRows(
			program.value.program_members,
			selectionsArray,
			['name', 'member_username']
		)
	}
	dirty.value = true
	unselectAll()
}

const deleteDocMutation = useFrappeMutation({
	run: () => deleteDoc('LMS Program', programId.value),
	refreshes: programReads,
})

const deleteProgram = () => {
	if (isNew.value || !canEdit.value) return
	dialog.confirm({
		title: __('Delete Program'),
		message: __(
			'Are you sure you want to delete this program? This action cannot be undone.'
		),
		actions: [
			{
				label: __('Delete'),
				theme: 'red',
				variant: 'solid',
				async onClick({ close: closeDialog }: { close: () => void }) {
					await deleteDocMutation.run(undefined, {
						onSuccess() {
							toast.success(__('Program deleted successfully'))
							emit('saved')
							closeDialog()
							close()
						},
						onError(err: FrappeError) {
							toast.warning(resourceErrorMessage(err, __('Error')))
							closeDialog()
						},
					})
				},
			},
		],
	})
}

const courseColumns = computed(() => {
	return [
		{
			label: __('Title'),
			key: isNew.value ? 'course' : 'course_title',
			width: 1,
		},
	]
})

// Saved rows by name, new ones by username. Only Moderators read `member`.
const memberRows = computed(() =>
	program.value.program_members.map((row: ProgramMember) => ({
		...row,
		key: row.name || row.member_username,
	}))
)

const memberColumns = computed(() => {
	return [
		{
			label: __('Full Name'),
			key: 'full_name',
			width: 3,
			align: 'left',
		},
	]
})
</script>
