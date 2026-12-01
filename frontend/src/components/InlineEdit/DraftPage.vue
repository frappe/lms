<template>
	<div class="flex min-h-full flex-col">
		<PageHeader :breadcrumbs="breadcrumbs">
			<template #status>
				<Badge theme="amber">{{ __('Draft') }}</Badge>
			</template>
			<template #actions>
				<div v-if="canCreate" class="flex items-center gap-2">
					<Tooltip :text="text.saveFirst">
						<span>
							<Button variant="outline" disabled>
								<template #prefix>
									<span class="lucide-eye size-4" />
								</template>
								{{ __('Student view') }}
							</Button>
						</span>
					</Tooltip>
					<Tooltip :text="text.saveFirst">
						<span>
							<Button variant="subtle" disabled>{{ __('Publish') }}</Button>
						</span>
					</Tooltip>
					<FormSaveButton :form="form" />
				</div>
			</template>
		</PageHeader>
		<p v-if="!canCreate" class="p-5 text-p-base text-ink-gray-6">
			{{ text.notPermitted }}
		</p>
		<template v-else>
			<div v-if="!bannerDismissed" class="px-5 pt-5">
				<Alert
					icon="lucide-pencil"
					:title="text.bannerTitle"
					:description="text.bannerDescription"
					dismissible
					@dismiss="bannerDismissed = true"
				/>
			</div>
			<slot />
		</template>
	</div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Alert, Badge, Button, Tooltip, usePageMeta } from 'frappe-ui'
import { useTelemetry } from '@framework/ui/telemetry/index'
import FormSaveButton from '@/components/InlineEdit/FormSaveButton.vue'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import { filledFields, takeFormSource } from '@/composables/formTracking'
import {
	saveShortcut,
	useKeyboardShortcuts,
} from '@/composables/useKeyboardShortcuts'
import type { RecordForm } from '@/composables/useRecordForm'
import { useUnsavedChangesGuard } from '@/composables/useDirtyGuard'

type DraftForm = RecordForm & {
	hasEdits: NonNullable<RecordForm['hasEdits']>
	/** The record's name once its first save created it. */
	created: { value: string | null }
}

/** A course or batch page before its first save: the overview, editable in place. */
const props = defineProps<{
	kind: 'course' | 'batch'
	form: DraftForm
	doc: Record<string, unknown> | null | undefined
	canCreate: boolean
}>()

const router = useRouter()
const { capture } = useTelemetry()
const bannerDismissed = ref<boolean>(false)
// Set while Save and leave creates the record, so it goes where the user was headed.
let isLeaving = false

const text = computed(() =>
	props.kind === 'course'
		? {
				list: __('Courses'),
				untitled: __('New course'),
				saveFirst: __('Save the course first'),
				notPermitted: __('You are not permitted to create a course.'),
				bannerTitle: __('This is your course page'),
				bannerDescription: __(
					'Learners see it exactly like this. Click any grey placeholder to fill it in, then save.'
				),
		  }
		: {
				list: __('Batches'),
				untitled: __('New batch'),
				saveFirst: __('Save the batch first'),
				notPermitted: __('You are not permitted to create a batch.'),
				bannerTitle: __('This is your batch page'),
				bannerDescription: __(
					'Learners see it like this. Fill in the grey placeholders, then save. Classes, announcements and the dashboard open after the first save.'
				),
		  }
)

const routes = computed(() =>
	props.kind === 'course'
		? { list: 'Courses', draft: 'NewCourse', detail: 'CourseDetail' }
		: { list: 'Batches', draft: 'NewBatch', detail: 'BatchDetail' }
)

const title = computed<string>(() => String(props.doc?.title ?? '').trim())

const breadcrumbs = computed(() => [
	{ label: text.value.list, route: { name: routes.value.list } },
	...(title.value
		? [{ label: title.value, route: { name: routes.value.draft } }]
		: []),
])

// Sync, so a create during Save and leave sees `isLeaving` still set.
watch(
	() => props.form.created.value,
	(name) => {
		if (!name || isLeaving) return
		router.replace({
			name: routes.value.detail,
			params: { [`${props.kind}Name`]: name },
			hash: '#overview',
		})
	},
	{ flush: 'sync' }
)

useUnsavedChangesGuard({
	isDirty: () => props.form.hasEdits.value,
	isSaving: () => props.form.isSaving.value,
	save: async () => {
		isLeaving = true
		try {
			return await props.form.submit()
		} finally {
			isLeaving = false
		}
	},
})

useKeyboardShortcuts({
	active: () => props.canCreate,
	ignoreTyping: false,
	shortcuts: [saveShortcut(() => props.form.submit())],
})

usePageMeta(() => ({ title: title.value || text.value.untitled }))

onMounted(() =>
	capture(`${props.kind}_form_opened`, { source: takeFormSource() })
)
onBeforeUnmount(() => {
	if (props.form.created.value || !props.doc) return
	capture(`${props.kind}_form_closed`, {
		data: props.doc,
		filled_fields: filledFields(props.doc),
	})
})
</script>
