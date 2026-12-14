<template>
	<FormShell
		:title="__('Import Course from ZIP')"
		size="lg"
		:message="refusal"
		@close="close"
	>
		<template #default>
			<div data-testid="course-import-fields" class="text-p-base">
				<div
					v-if="!zip"
					@dragover.prevent
					@drop.prevent="(e) => uploadFile(e)"
					class="h-[120px] flex flex-col items-center justify-center bg-surface-gray-1 border border-dashed border-outline-gray-3 rounded-5"
				>
					<div v-if="!uploading" class="w-4/5 text-center">
						<span
							class="lucide-upload-cloud size-6 text-ink-gray-6 mx-auto mb-2.5"
						/>
						<input
							ref="fileInput"
							type="file"
							class="hidden"
							accept=".zip"
							@change="(e) => uploadFile(e)"
						/>
						<div class="leading-5 text-ink-gray-9">
							{{ __('Drag and drop a ZIP file, or upload from your') }}
							<button
								type="button"
								@click="openFileSelector"
								class="cursor-pointer font-semibold hover:underline"
							>
								{{ __('Device') }}
							</button>
						</div>
					</div>
					<div
						v-else-if="uploading"
						class="w-fit bg-surface-base border rounded-5 p-2 my-4"
					>
						<div class="space-y-2">
							<div class="font-medium">
								{{ uploadingFile.name }}
							</div>
							<div class="text-ink-gray-6">
								{{ convertToMB(uploaded) }} of {{ convertToMB(total) }}
							</div>
						</div>
						<div class="w-full bg-surface-gray-1 h-1 rounded-full mt-3">
							<div
								class="bg-surface-gray-10 h-1 rounded-full transition-all duration-500 ease-in-out"
								:style="`width: ${uploadProgress}%`"
							></div>
						</div>
					</div>
				</div>
				<div
					v-else-if="zip"
					class="h-[120px] flex items-center justify-center bg-surface-gray-1 border border-dashed border-outline-gray-3 rounded-5"
				>
					<div
						class="w-fit bg-surface-base border rounded-5 p-2 flex items-center justify-between gap-x-4 mx-5"
					>
						<div class="space-y-2">
							<div class="font-medium leading-5 text-ink-gray-9">
								{{ zip.file_name || zip.name }}
							</div>
							<div v-if="zip.file_size" class="text-ink-gray-6">
								{{ convertToMB(zip.file_size) }}
							</div>
						</div>
						<button
							type="button"
							class="-m-1 size-6 p-1 text-ink-red-5 cursor-pointer"
							:aria-label="__('Remove file')"
							@click="deleteFile"
						>
							<span class="lucide-trash-2 size-4" aria-hidden="true" />
						</button>
					</div>
				</div>
			</div>
		</template>
		<template #actions>
			<HeaderButton
				data-testid="course-import-submit"
				:label="__('Import')"
				variant="solid"
				:loading="courseImport.loading"
				@click="importZip"
			/>
		</template>
	</FormShell>
</template>
<script setup lang="ts">
// `size="lg"` is stated because it is frappe-ui's Dialog default
// (Dialog.vue:260), which is what this rendered at before it had a URL, while
// FormShell defaults to 3xl. Without it the desktop dialog changes width.
import { FileUploadHandler, toast } from 'frappe-ui'
import { ZIP_UPLOAD_ENDPOINT } from '@/utils/zipUpload'
import { computed, reactive, ref } from 'vue'
import FormShell from '@/components/FormShell.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import { useFormRoute } from '@/composables/useFormRoute'
import { usersStore } from '@/stores/user'
import { resourceErrorMessage } from '@/utils/resource'
import { useFrappePostCall, useFrappeMutation } from '@/data'

const fileInput = ref<HTMLInputElement | null>(null)
const zip = ref<any | null>(null)
const uploaded = ref(0)
const total = ref(0)
const uploading = ref(false)
const uploadingFile = ref<any | null>(null)

const { close, saveAndReplace } = useFormRoute({ name: 'Courses' })

// The gate Courses.vue puts on its "Import via ZIP" item, re-checked for a
// typed URL. UX only: import_course_from_zip checks the role itself.
const { userResource } = usersStore()
const canImport = computed(() => Boolean(userResource.data?.is_system_manager))

const refusal = computed(() =>
	canImport.value
		? null
		: __('Only a System Manager can import courses from a ZIP.')
)

const openFileSelector = () => {
	fileInput.value?.click()
}

const uploadProgress = computed(() => {
	if (total.value === 0) return 0
	return Math.floor((uploaded.value / total.value) * 100)
})

const extractFile = (e: Event): File | null => {
	const inputFiles = (e.target as HTMLInputElement)?.files
	const dt = (e as DragEvent).dataTransfer?.files

	return inputFiles?.[0] || dt?.[0] || null
}

const validateFile = (file: File) => {
	const extension = file.name.split('.').pop()?.toLowerCase()
	if (extension !== 'zip') {
		toast.error('Please upload a valid ZIP file.')
		console.error('Please upload a valid ZIP file.')
	}
	return extension
}

const uploadFile = (e: Event) => {
	const file = extractFile(e)
	if (!file) return

	let fileType = validateFile(file)
	if (fileType !== 'zip') return

	uploadingFile.value = file
	const uploader = new FileUploadHandler()

	uploader.on('start', () => {
		uploading.value = true
	})

	uploader.on('progress', (data: { uploaded: number; total: number }) => {
		uploaded.value = data.uploaded
		total.value = data.total
	})

	uploader.on('error', (error: any) => {
		uploading.value = false
		toast.error(__('File upload failed. Please try again.'))
		console.error('File upload error:', error)
	})

	uploader.on('finish', () => {
		uploading.value = false
	})
	uploader
		.upload(file, {
			private: true,
			upload_endpoint: ZIP_UPLOAD_ENDPOINT,
		})
		.then((data: any) => {
			zip.value = data
		})
		.catch((error: any) => {
			console.error('File upload error:', error)
			toast.error(__('File upload failed. Please try again.'))
			uploading.value = false
			uploadingFile.value = null
			uploaded.value = 0
			total.value = 0
		})
}

const courseImport = reactive(
	useFrappePostCall<{ message: ImportResult }>(
		'lms.lms.course_transfer.importer.import_course_from_zip'
	)
)

const courseImportMutation = useFrappeMutation({ run: courseImport.call })

const importZip = () => {
	if (!canImport.value || courseImport.loading) return
	if (!zip.value) return
	const zipFilePath = zip.value.file_url
	courseImportMutation.run(
		{ zip_file_path: zipFilePath },
		{
			onSuccess({ message: data }) {
				toast.success(__('Course imported successfully'))
				warnSkippedPeople(data.skipped_people)
				deleteFile()
				// replace, not push: the form's history entry is consumed so Back
				// reaches the list rather than a stale, empty import form.
				saveAndReplace({
					name: 'CourseDetail',
					params: { courseName: data.course },
				})
			},
			onError(error) {
				// The reason is in error.messages, so go through resourceErrorMessage.
				toast.error(
					resourceErrorMessage(
						error,
						__('Error importing course: {0}').format(error.message)
					)
				)
				console.error('Error importing course:', error)
			},
		}
	)
}

type SkippedPerson = {
	email: string
	username: string
	mobile_no: string
	reason: string
}
type ImportResult = { course: string; skipped_people: SkippedPerson[] }

const warnSkippedPeople = (people: SkippedPerson[]) => {
	if (!people.length) return
	const names = people.map(
		(person) =>
			`${person.email || person.username || person.mobile_no} (${
				person.reason
			})`
	)
	toast.warning(
		__('These people were not added to the course: {0}').format(
			names.join(', ')
		)
	)
}

const deleteFile = () => {
	zip.value = null
}

const convertToMB = (bytes: number) => {
	return (bytes / 1024 / 1024).toFixed(2) + ' MB'
}
</script>
