<template>
	<div :id="notesLabelId" class="text-lg-semibold mb-4 text-ink-gray-9">
		{{ __('My Notes') }}
	</div>
	<RichTextEditor
		:ariaLabelledby="notesLabelId"
		:content="note"
		:placeholder="__('Make notes for quick revision. Press / for menu.')"
		@change="(val: string) => updateNoteText(val)"
		:editable="true"
		:uploadArgs="{
			private: true,
		}"
		variant="ghost"
		minHeight="200px"
		editorClass="prose prose-sm max-w-none"
	/>
</template>
<script setup lang="ts">
import { useDebounceFn } from '@vueuse/core'
import { ref, onBeforeUnmount, onMounted, useId, watch } from 'vue'
import type { Note, Notes } from '@/types'
import { useFrappe } from '@/data'
import { blockQuotesClick } from '@/utils/'
import RichTextEditor from '@/components/RichTextEditor.vue'

const notesLabelId = useId()
const note = ref<string | null>(null)
const currentNoteName = ref<string | null>(null)
const notes = defineModel<Notes>('notes')
const emit = defineEmits<{
	(e: 'updateNotes'): void
}>()

const props = defineProps<{
	lesson: string
}>()

let unsaved = false
const { call } = useFrappe()

const SAVE_NOTE = 'lms.lms.doctype.lms_lesson_note.lms_lesson_note.save_note'

onMounted(() => {
	updateCurrentNote()
})

watch(
	() => notes.value?.data,
	() => {
		// A list arriving late must not replace what is being typed.
		if (!unsaved) updateCurrentNote()
		blockQuotesClick()
	}
)

const updateCurrentNote = () => {
	const currentNote = notes.value?.data?.filter((row: Note) => {
		return !row.highlighted_text && row.note !== ''
	})
	if (currentNote?.length === 0) {
		note.value = null
		currentNoteName.value = null
		return
	} else if (currentNote && currentNote.length > 0) {
		currentNoteName.value = currentNote[0].name
		note.value = currentNote[0].note || null
	}
}

const updateNoteText = (val: string) => {
	note.value = val
	unsaved = true
	debouncedSave()
}

const saveUnsaved = () => {
	if (unsaved) saveNotes()
}
const debouncedSave = useDebounceFn(saveUnsaved, 2000)
// Leaving the lesson keeps what was typed last.
onBeforeUnmount(saveUnsaved)

// A save while the first insert is in flight would insert a second note, so it
// waits and runs as an update once the insert lands.
const creating = ref(false)
const saveAfterCreate = ref(false)

const saveNotes = () => {
	unsaved = false
	if (creating.value) {
		saveAfterCreate.value = true
		return
	}
	if (currentNoteName.value) {
		updateNote()
	} else {
		createNote()
	}
}

const finishCreate = () => {
	creating.value = false
	if (!saveAfterCreate.value) return
	saveAfterCreate.value = false
	saveNotes()
}

const createNote = () => {
	creating.value = true
	call
		.post<{ message: Note }>(SAVE_NOTE, {
			lesson: props.lesson,
			note: note.value,
			color: 'Yellow',
		})
		.then(({ message: data }) => {
			currentNoteName.value = data.name || null
			emit('updateNotes')
		})
		.catch((err) => console.error('Error creating note:', err))
		.finally(finishCreate)
}

const updateNote = () => {
	if (!currentNoteName.value) return
	call
		.post(SAVE_NOTE, {
			lesson: props.lesson,
			name: currentNoteName.value,
			note: note.value,
		})
		.then(() => emit('updateNotes'))
		.catch((err) => console.error('Error updating note:', err))
}
</script>
