import { computed, reactive, ref } from 'vue'
import { useFrappe } from '@/data'
import {
	MAX_OPTIONS,
	blankOptionFields,
	isQuestionValid,
	toBackendType,
	toUiType,
} from '@/utils/quizQuestion'
import type { QuestionFields, UiType } from '@/utils/quizQuestion'

/** One saved LMS Question, as the server sends it. */
export type QuestionDoc = QuestionFields & { name: string }

const DOCTYPE = 'LMS Question'

// Rejects with the FrappeError, so the caller owns the failure.
const submit = <T>(url: string, params: object): Promise<T> =>
	useFrappe()
		.call.post<{ message: T }>(url, params)
		.then((body) => body.message)

export const getQuestion = (name: string) =>
	submit<QuestionDoc>('frappe.client.get', { doctype: DOCTYPE, name })

export const updateQuestion = (name: string, fieldname: QuestionFields) =>
	submit<QuestionDoc>('frappe.client.set_value', {
		doctype: DOCTYPE,
		name,
		fieldname,
	})

export const createQuestion = (fields: QuestionFields) =>
	submit<QuestionDoc>('frappe.client.insert', {
		doc: { doctype: DOCTYPE, ...fields },
	})

/**
 * A working copy seeded from `uiType` and `marks`. Marks are the question's own
 * field: a quiz row starts on this number and may still carry a different one
 * of its own afterwards.
 */
export function useQuestionDoc({
	uiType: seedUiType = 'single',
	marks = 1,
}: { uiType?: UiType; marks?: number } = {}) {
	const seedFields = () => ({
		question: '',
		...toBackendType(seedUiType),
		marks,
		...blankOptionFields(),
	})

	const uiType = ref<UiType>(seedUiType)
	const working = reactive<QuestionFields>(seedFields())
	const loaded = ref(false)

	const isValid = computed(() => isQuestionValid(working, uiType.value))

	// applyDoc copies only keys the skeleton already has, so this stays the whole
	// document however many fields the server grows.
	const fields = () => ({ ...working })

	// For the surface that leaves working.type alone while editing and resolves
	// it once, on save.
	const fieldsWithType = () => ({
		...working,
		...toBackendType(uiType.value),
	})

	/** `overrides` win over the doc, for a field the caller owns rather than the bank record. */
	const applyDoc = (doc: QuestionFields, overrides?: QuestionFields) => {
		// The blank skeleton first, so a previous question's options go away
		// instead of surviving wherever this one leaves a gap.
		Object.assign(working, blankOptionFields())
		for (const [key, value] of Object.entries(doc))
			if (key in working) Object.assign(working, { [key]: value })
		// The server sends these as 1/0/null and the checkboxes want a number, so
		// a null against a 0 would read as an edit to anything diffing the two.
		for (let i = 1; i <= MAX_OPTIONS; i++)
			working[`is_correct_${i}`] = doc[`is_correct_${i}`] ? 1 : 0
		if (overrides) Object.assign(working, overrides)
		uiType.value = toUiType(doc)
		loaded.value = true
	}

	const load = async (name: string, overrides?: QuestionFields) =>
		applyDoc(await getQuestion(name), overrides)

	const reset = () => {
		Object.assign(working, seedFields())
		uiType.value = seedUiType
		loaded.value = false
	}

	return {
		uiType,
		working,
		loaded,
		isValid,
		fields,
		fieldsWithType,
		applyDoc,
		load,
		reset,
	}
}
