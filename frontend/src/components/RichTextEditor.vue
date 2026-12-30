<template>
	<div
		ref="editorBox"
		data-testid="rich-text-editor"
		:class="boxClasses"
		@focusin="menuShown = true"
		@focusout="hideMenu"
		@pointerdown.capture="markTouched"
		@keydown.capture="markTouched"
		@paste.capture="markTouched"
		@drop.capture="markTouched"
	>
		<Editor
			ref="editorRef"
			v-model="html"
			:extensions="extensions"
			:editable="editable"
			:placeholder="placeholder"
			:upload-function="uploadFile"
			format="html"
			@focus="onFocus"
			@blur="onBlur"
		>
			<template #default>
				<EditorFixedMenu
					v-if="fixedMenu || menuOnFocus"
					:class="[toolbarClasses, menuOnFocus && !menuShown && 'hidden']"
					:items="toolbar ?? FULL_TOOLBAR"
				/>
				<EditorContent
					:id="id"
					:class="[editorClass, contentClasses]"
					:aria-label="ariaLabel"
					:aria-labelledby="ariaLabelledby"
					:aria-required="
						ariaRequired === undefined ? undefined : String(ariaRequired)
					"
					:aria-invalid="
						ariaInvalid === undefined ? undefined : String(ariaInvalid)
					"
				/>
			</template>
		</Editor>
	</div>
</template>

<script setup lang="ts">
import { computed, ref, useTemplateRef, watch } from 'vue'
import { useEventListener } from '@vueuse/core'
import { uploadFile as uploadFileInChunks } from '@/utils/chunkedUpload'
import type { UploadOptions } from 'frappe-ui'
import {
	AlignCenter,
	AlignLeft,
	AlignRight,
	Blockquote,
	Bold,
	BulletList,
	Editor,
	EditorContent,
	EditorFixedMenu,
	FontColor,
	HeadingGroup,
	HorizontalRule,
	InlineCode,
	InsertIframe,
	InsertImage,
	InsertLink,
	InsertTable,
	InsertVideo,
	Italic,
	OrderedList,
	Redo,
	RichTextKit,
	Separator,
	Strike,
	Undo,
} from 'frappe-ui/editor'
import type {
	MentionSuggestionItem,
	MenuItem,
	UploadFunction,
} from 'frappe-ui/editor'
import {
	boxClass,
	contentClass,
	toolbarClass,
} from '@/components/richTextEditorClasses'
import type {
	RichTextEditorMaxHeight,
	RichTextEditorMinHeight,
	RichTextEditorVariant,
} from '@/components/richTextEditorClasses'

const props = withDefaults(
	defineProps<{
		content?: string | null
		editable?: boolean
		fixedMenu?: boolean
		/** A sticky toolbar that shows only while the editor has focus. */
		menuOnFocus?: boolean
		toolbar?: MenuItem[]
		/** Document-like padding inside a boxed editor. */
		roomy?: boolean
		variant?: RichTextEditorVariant
		minHeight?: RichTextEditorMinHeight | null
		maxHeight?: RichTextEditorMaxHeight | null
		fill?: boolean
		editorClass?: string
		placeholder?: string
		mentions?: MentionSuggestionItem[] | null
		uploadArgs?: Pick<
			UploadOptions,
			'private' | 'folder' | 'doctype' | 'docname' | 'fieldname'
		>
		id?: string
		ariaLabel?: string
		ariaLabelledby?: string
		ariaRequired?: boolean
		ariaInvalid?: boolean
	}>(),
	{
		content: '',
		editable: true,
		fixedMenu: false,
		menuOnFocus: false,
		toolbar: undefined,
		roomy: false,
		variant: 'outline',
		minHeight: null,
		maxHeight: null,
		fill: false,
		editorClass: 'prose-sm',
		placeholder: '',
		mentions: null,
		uploadArgs: undefined,
		id: undefined,
		ariaLabel: undefined,
		ariaLabelledby: undefined,
		ariaRequired: undefined,
		ariaInvalid: undefined,
	}
)

const emit = defineEmits<{
	change: [value: string]
	blur: [event: FocusEvent]
}>()

const boxClasses = computed(() =>
	boxClass(props.variant, props.ariaInvalid === true, props.fill)
)
const toolbarClasses = computed(() =>
	toolbarClass(props.variant, props.menuOnFocus)
)
const contentClasses = computed(() =>
	contentClass(
		props.variant,
		props.minHeight,
		props.maxHeight,
		props.fill,
		props.roomy
	)
)

const editorRef = useTemplateRef<InstanceType<typeof Editor>>('editorRef')
const editorBox = useTemplateRef<HTMLElement>('editorBox')

defineExpose({
	focus: () => editorRef.value?.editor?.commands.focus('end'),
})

const FULL_TOOLBAR: MenuItem[] = [
	HeadingGroup,
	Separator,
	Bold,
	Italic,
	Strike,
	InsertLink,
	FontColor,
	Separator,
	BulletList,
	OrderedList,
	Separator,
	AlignLeft,
	AlignCenter,
	AlignRight,
	Separator,
	InsertImage,
	InsertVideo,
	Blockquote,
	InlineCode,
	InsertIframe,
	Separator,
	HorizontalRule,
	InsertTable,
	Separator,
	Undo,
	Redo,
]

// Editor reads extensions once at setup. The items getter lets a mention
// list that loads later reach the @ menu.
const extensions = [
	RichTextKit.configure({
		mention: props.mentions ? { items: () => props.mentions ?? [] } : false,
	}),
]

// Uploads default to private so editor images are not served from the
// unauthenticated /files/ path.
const uploadFile: UploadFunction = (file, options) =>
	uploadFileInChunks(
		file,
		{ private: true, ...props.uploadArgs },
		(loaded, total) =>
			options?.onProgress?.({
				loaded,
				total,
				percent: total ? Math.round((loaded / total) * 100) : 100,
			}),
		options?.signal
	)

const html = ref(props.content ?? '')
const hasFocus = ref(false)
// True until the user touches the editor (focus, pointer, key, paste or drop).
// Loading stored HTML makes the editor
// rewrite it (collapsed spaces, no newlines between blocks); that rewrite is not
// an edit, so it must not mark the form unsaved.
let pristine = true

function markTouched() {
	pristine = false
}

function onFocus() {
	hasFocus.value = true
	markTouched()
}

// The toolbar takes room while shown, so hiding it the moment a press elsewhere
// takes focus would move what is under the pointer before the click lands.
const menuShown = ref(false)
let pressing = false
useEventListener(document, 'pointerdown', () => (pressing = true), true)
useEventListener(document, ['pointerup', 'pointercancel'], () => {
	pressing = false
	if (!editorBox.value?.contains(document.activeElement))
		menuShown.value = false
})

function hideMenu(event: FocusEvent) {
	const next = event.relatedTarget as Node | null
	if (!pressing && !editorBox.value?.contains(next)) menuShown.value = false
}

function onBlur(event: FocusEvent) {
	hasFocus.value = false
	emit('blur', event)
}

watch(
	() => props.content,
	(value) => {
		if (hasFocus.value) return
		if ((value ?? '') !== html.value) {
			pristine = true
			html.value = value ?? ''
		}
	}
)

watch(html, (value) => {
	if (pristine) return
	if (value !== (props.content ?? '')) emit('change', value)
})
</script>
