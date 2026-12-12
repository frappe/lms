<template>
	<div>
		<ul v-if="sources.length" class="space-y-1">
			<li v-for="source in sources" :key="source.title" class="py-1.5">
				<div class="flex items-center gap-3">
					<!-- The tile's colour says what kind it is: file, web page or course. -->
					<span
						class="flex size-8 shrink-0 items-center justify-center rounded-6"
						:class="sourceKind(source).tile"
						aria-hidden="true"
					>
						<span :class="sourceKind(source).icon" class="size-4" />
					</span>
					<div class="min-w-0 flex-1">
						<!-- Each kind opens where it lives, in a new tab: the file, the page, the course. -->
						<a
							v-if="linkOf(source)"
							:href="safeUrl(linkOf(source))"
							v-external
							class="block truncate text-p-base text-ink-gray-9 underline-offset-2 hover:underline"
							:aria-label="__('Open {0} in a new tab').format(source.title)"
						>
							{{ source.title }}
						</a>
						<div v-else class="truncate text-p-base text-ink-gray-9">
							{{ source.title }}
						</div>
						<div
							class="truncate text-p-sm"
							:class="
								source.status === 'Failed'
									? 'text-ink-red-6'
									: 'text-ink-gray-6'
							"
						>
							{{ sourceDetail(source) }}
						</div>
					</div>
					<LoadingIndicator
						v-if="source.status === 'Reading'"
						class="size-3.5 shrink-0 text-ink-gray-6"
					/>
					<Button
						v-else-if="
							!readOnly && source.status === 'Failed' && canRetry(source)
						"
						variant="ghost"
						:loading="retrying === source.title"
						:label="__('Try again')"
						@click="tryAgain(source)"
					/>
					<Button
						v-if="!readOnly"
						variant="ghost"
						:aria-label="__('Remove {0}').format(source.title)"
						:loading="removing === source.title"
						@click="confirmRemove(source)"
					>
						<template #icon>
							<span class="lucide-x size-4 text-ink-gray-6" />
						</template>
					</Button>
				</div>
				<!-- The bar is full width, so the indent under the title sits on a wrapper: on the
				     bar it pushed the bar past the row's end. -->
				<div
					v-if="source.status === 'Reading' && source.total"
					class="ms-11 mt-1.5"
				>
					<Progress
						size="sm"
						:value="Math.round(((source.page || 0) / source.total) * 100)"
					/>
				</div>
			</li>
		</ul>
		<AddMaterialMenu
			v-if="showAdd"
			ref="menu"
			buttonClass="mt-1"
			:label="sources.length ? __('Add more') : __('Add material')"
			:ensureCourse="ensureCourse"
			@changed="(next) => emit('changed', next)"
		/>
	</div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { Button, dialog, LoadingIndicator, Progress, toast } from 'frappe-ui'
import { useFrappe } from '@/data'
import AddMaterialMenu from '@/components/Courses/AddMaterialMenu.vue'
import { getLmsRoute } from '@/utils/basePath'
import { safeUrl } from '@/utils/safeUrl'
import { sourceDetail, sourceKind, type MaterialSource } from '@/utils/aiCourse'

const { call } = useFrappe()

const props = withDefaults(
	defineProps<{
		sources: MaterialSource[]
		/** Creates the course on the first thing added, when there is none yet. */
		ensureCourse: () => Promise<string>
		/** The course's uploaded files by name, so each opens where it lives. */
		files?: Record<string, string>
		showAdd?: boolean
		/** Material that can no longer change, such as a started course's: no remove or retry. */
		readOnly?: boolean
	}>(),
	{ showAdd: true, files: () => ({}) }
)
const emit = defineEmits<{ changed: [sources: MaterialSource[]] }>()

const menu = ref<InstanceType<typeof AddMaterialMenu> | null>(null)
const removing = ref<string | null>(null)
const retrying = ref<string | null>(null)

const linkOf = (source: MaterialSource): string | undefined => {
	if (source.url) return source.url
	if (source.course) return getLmsRoute(`courses/${source.course}`)
	return props.files[source.title]
}

const canRetry = (source: MaterialSource) =>
	Boolean(source.course || source.url || props.files[source.title])

const tryAgain = async (source: MaterialSource) => {
	retrying.value = source.title
	try {
		const course = await props.ensureCourse()
		const [method, args]: [string, Record<string, unknown>] = source.course
			? ['reread_course', { source_course: source.course }]
			: source.url
			? ['add_url', { url: source.url }]
			: ['add_source', { file_url: props.files[source.title] }]
		emit(
			'changed',
			(await call.post(`lms.lms.ai.api.${method}`, { course, ...args })).message
		)
	} catch (err) {
		toast.error((err as Error).message)
	} finally {
		retrying.value = null
	}
}

// Removing material changes what Lumi teaches from, so it asks first.
const confirmRemove = (source: MaterialSource) =>
	dialog.confirm({
		title: __('Remove {0}?').format(source.title),
		message: source.course
			? __(
					'Lumi stops teaching from this course. Lessons already drafted keep their wording. You can add it again later.'
			  )
			: __(
					"Lumi stops teaching from it and can't cite it any more. Lessons already drafted keep their wording. You can add it again later."
			  ),
		actions: [
			{
				label: __('Remove'),
				theme: 'red',
				variant: 'solid',
				onClick: async ({ close }: { close: () => void }) => {
					close()
					await remove(source.title)
				},
			},
		],
	})

const remove = async (document: string) => {
	removing.value = document
	try {
		const course = await props.ensureCourse()
		emit(
			'changed',
			await call.post('lms.lms.ai.api.remove_source', { course, document })
		)
	} catch (err) {
		toast.error((err as Error).message)
	} finally {
		removing.value = null
	}
}

/** A file dropped on the page, uploaded already: read it into the course. */
const add = (fileUrl: string) => menu.value?.addFile(fileUrl)

defineExpose({ add })
</script>
