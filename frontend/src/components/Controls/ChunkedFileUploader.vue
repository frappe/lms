<template>
	<div>
		<input
			ref="input"
			type="file"
			class="hidden"
			:accept="accept"
			@change="onFileAdd"
		/>
		<slot
			v-bind="{
				file,
				uploading,
				progress,
				uploaded,
				total,
				error,
				success,
				openFileSelector,
			}"
		/>
	</div>
</template>
<script setup lang="ts">
import { computed, ref } from 'vue'
import { uploadFile } from '@/utils/chunkedUpload'

/** frappe-ui's FileUploader, but sends the file in chunks so the web server's body limit can't refuse it. */
const props = withDefaults(
	defineProps<{
		fileTypes?: string | string[]
		private?: boolean
		folder?: string
		doctype?: string
		docname?: string
		fieldname?: string
		validateFile?: (
			file: File
		) => string | Error | null | undefined | void | Promise<unknown>
		/** Replaces upload_file, for a file that goes to another endpoint. */
		upload?: (
			file: File,
			onProgress: (uploaded: number, total: number) => void
		) => Promise<any>
	}>(),
	{ private: true }
)
const emit = defineEmits<{ success: [data: any]; failure: [error: unknown] }>()

const input = ref<HTMLInputElement | null>(null)
const file = ref<File | null>(null)
const uploading = ref(false)
const uploaded = ref(0)
const total = ref(0)
const error = ref<string | null>(null)
const success = ref(false)

const accept = computed(() =>
	Array.isArray(props.fileTypes) ? props.fileTypes.join(',') : props.fileTypes
)
const progress = computed(() =>
	total.value ? Math.floor((uploaded.value / total.value) * 100) : 0
)

const openFileSelector = () => input.value?.click()

const fail = (reason: unknown) => {
	error.value = reason instanceof Error ? reason.message : String(reason)
	emit('failure', reason)
}

async function onFileAdd(event: Event) {
	const target = event.target as HTMLInputElement
	const selected = target.files?.[0] || null
	target.value = ''
	if (!selected) return
	file.value = selected
	error.value = null
	success.value = false

	const invalid = await Promise.resolve(props.validateFile?.(selected)).catch(
		(reason) => reason
	)
	if (invalid) return fail(invalid)

	uploading.value = true
	uploaded.value = 0
	total.value = selected.size
	try {
		const onProgress = (done: number, size: number) => {
			uploaded.value = done
			total.value = size
		}
		const data = await (props.upload
			? props.upload(selected, onProgress)
			: uploadFile(
					selected,
					{
						private: props.private,
						folder: props.folder,
						doctype: props.doctype,
						docname: props.docname,
						fieldname: props.fieldname,
					},
					onProgress
			  ))
		success.value = true
		emit('success', data)
	} catch (reason) {
		fail(reason)
	} finally {
		uploading.value = false
	}
}
</script>
