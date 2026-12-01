<template>
	<DraftPage
		v-if="mode === 'write'"
		kind="course"
		:form="form"
		:doc="form.resource.doc"
		:canCreate="canCreateCourse()"
	>
		<CourseOverview :course="course" />
	</DraftPage>
	<div v-else class="flex min-h-full flex-col">
		<PageHeader :breadcrumbs="breadcrumbs" />
		<p v-if="!canCreateCourse()" class="p-5 text-p-base text-ink-gray-6">
			{{ __('Only course creators can build courses.') }}
		</p>
		<div v-else class="mx-auto w-full max-w-[680px] px-4 py-10 sm:py-16">
			<input
				v-model="title"
				class="w-full border-none bg-transparent p-0 text-3xl-semibold text-ink-gray-9 outline-none ring-0 placeholder:text-ink-gray-4 focus:ring-0"
				:placeholder="__('Course title')"
				:aria-label="__('Course title')"
				autofocus
			/>
			<NewAICourse
				v-if="mode === 'ai'"
				v-model:title="title"
				:course="aiCourse"
				:pendingFile="pendingFile"
				@created="onAICourseCreated"
			/>
			<template v-else>
				<h2 class="mt-11 text-base-semibold text-ink-gray-9">
					{{ __('How do you want to build it?') }}
				</h2>
				<div class="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
					<button
						type="button"
						class="flex min-h-[168px] sm:min-h-[236px] w-full flex-col rounded-7 border p-5 text-start transition-colors hover:bg-surface-gray-1"
						:class="
							dragging
								? 'border-dashed border-outline-gray-4 bg-surface-gray-1'
								: 'border-outline-gray-2'
						"
						@click="choose('ai')"
						@dragover.prevent="dragging = true"
						@dragleave="dragging = false"
						@drop.prevent="onDrop"
					>
						<span
							class="flex size-9 items-center justify-center rounded-full bg-surface-gray-2"
						>
							<span class="lucide-sparkles size-4 text-ink-gray-7" />
						</span>
						<span class="mt-4 text-base-semibold text-ink-gray-9">
							{{ __('Draft it with AI') }}
						</span>
						<span class="mt-1 text-p-base text-ink-gray-6">
							{{ __('Our AI tutor writes it for you') }}
						</span>
						<span
							class="mt-auto flex items-center gap-2 pt-6 text-p-base text-ink-gray-8"
						>
							<span
								class="lucide-arrow-right size-4 rtl:rotate-180"
								aria-hidden="true"
							/>
							{{
								uploading
									? __('Uploading your file')
									: __('Add material or describe it')
							}}
						</span>
					</button>
					<button
						type="button"
						class="flex min-h-[168px] sm:min-h-[236px] flex-col rounded-7 border border-outline-gray-2 p-5 text-start transition-colors hover:bg-surface-gray-1"
						@click="writeItYourself"
					>
						<span
							class="flex size-9 items-center justify-center rounded-full bg-surface-gray-2"
						>
							<span class="lucide-pencil size-4 text-ink-gray-7" />
						</span>
						<span class="mt-4 text-base-semibold text-ink-gray-9">
							{{ __('Write it yourself') }}
						</span>
						<span class="mt-1 text-p-base text-ink-gray-6">
							{{ __('Start with an empty course page') }}
						</span>
						<span
							class="mt-auto flex items-center gap-2 pt-6 text-p-base text-ink-gray-8"
						>
							<span
								class="lucide-arrow-right size-4 rtl:rotate-180"
								aria-hidden="true"
							/>
							{{ __('Open the course page') }}
						</span>
					</button>
				</div>
			</template>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, inject, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { FileUploadHandler, toast, usePageMeta } from 'frappe-ui'
import { useOnboarding } from '@framework/ui/components/Onboarding/index'
import DraftPage from '@/components/InlineEdit/DraftPage.vue'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import NewAICourse from '@/components/Courses/NewAICourse.vue'
import CourseOverview from '@/pages/Courses/CourseOverview.vue'
import { chaptersToCreate, useCourseDraft } from '@/composables/useCourseDraft'
import { canCreateCourse } from '@/utils'
import { seesOnboarding } from '@/utils/onboarding'
import { MATERIAL_TYPES } from '@/utils/aiCourse'
import type { CourseDetails, Resource, SessionUser } from '@/types'

const user = inject<SessionUser>('$user')!
const route = useRoute()
const router = useRouter()
const { updateOnboardingStep } = useOnboarding('learning')

// A title first, then a choice: the AI drafts it from material, or the author writes it.
// An AI course exists from its first file, and its name stays in the URL so a reload
// comes back to it.
// The choice lives in the address and each choice is a step in history, so Back returns to
// the two cards instead of leaving the page.
type Mode = 'choose' | 'ai' | 'write'
const mode = computed<Mode>(() => {
	if (route.query.ai || route.query.build === 'ai') return 'ai'
	return route.query.build === 'write' ? 'write' : 'choose'
})
const choose = (build: 'ai' | 'write') =>
	router.push({ query: { ...route.query, build } })
const title = ref<string>((route.query.title as string) || '')
const aiCourse = computed(() => (route.query.ai as string) || null)
const pendingFile = ref<string | null>(null)
const dragging = ref(false)

const breadcrumbs = [
	{ label: __('Courses'), route: { name: 'Courses' } },
	{ label: __('New course'), route: { name: 'NewCourse' } },
]

usePageMeta(() => ({ title: __('New course') }))

const startWithAI = (file: { file_url: string }) => {
	pendingFile.value = file.file_url
	choose('ai')
}

// A dropped file uploads the same way a browsed one does.
const uploading = ref(false)
const onDrop = async (event: DragEvent) => {
	dragging.value = false
	const file = event.dataTransfer?.files?.[0]
	if (!file) return
	const extension = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()
	if (!MATERIAL_TYPES.includes(extension))
		return toast.error(__('Add a PDF, Word, text or Markdown file.'))
	uploading.value = true
	try {
		const uploaded = await new FileUploadHandler().upload(file, {
			private: true,
		})
		startWithAI(uploaded)
	} catch (err) {
		toast.error((err as Error).message)
	} finally {
		uploading.value = false
	}
}

const onAICourseCreated = (name: string) =>
	router.replace({ query: { ...route.query, ai: name } })

// Whoever creates the course usually teaches it. Administrator is a system
// account, never an instructor.
const creator = user.data?.name
const form = useCourseDraft(
	creator && creator !== 'Administrator' ? creator : null,
	onCreated
)

const writeItYourself = () => {
	if (form.resource.doc) form.resource.doc.title = title.value
	choose('write')
}
watch(title, (value) => {
	if (mode.value !== 'write' && form.resource.doc)
		form.resource.doc.title = value
})

function onCreated(name: string): void {
	if (!seesOnboarding(user.data)) return
	updateOnboardingStep('create_first_course', true, false, () => {
		localStorage.setItem('firstCourse', name)
	})
	const outline = chaptersToCreate(form.draftChapters.value)
	if (outline.length) updateOnboardingStep('create_first_chapter')
	if (outline.some((chapter) => chapter.lessons.length)) {
		updateOnboardingStep('create_first_lesson')
	}
}

const course = reactive({
	data: computed(
		() =>
			({
				...form.resource.doc,
				name: '',
				title: form.resource.doc?.title?.trim() || '',
				instructors: [],
			} as unknown as CourseDetails)
	),
}) as unknown as Resource<CourseDetails | null>
</script>
