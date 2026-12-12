import { COURSE_FORM } from '@/composables/useRecordForm'
import { toast } from 'frappe-ui'
import { useFrappe } from '@/data'
import { computed, provide, reactive, ref, toRaw } from 'vue'
import type { ComputedRef, Ref } from 'vue'
import type { CourseForm } from '@/composables/useCourseForm'
import { updateMetaInfo } from '@/utils'
import { missingCourseFields } from '@/utils/courseForm'
import { useDraftRecord } from '@/composables/useDraftRecord'
import { shuffleThumbnail } from '@/utils/courseIcons'
import { sanitizeStringFields } from '@/utils/sanitizeOnWrite'
import type { CourseFormMeta, Resource } from '@/types'
import type { LMSCourse } from '@/types/lms/LMSCourse'

export interface DraftChapter {
	title: string
	lessons: string[]
}

export interface CourseDraft extends CourseForm {
	draftChapters: Ref<DraftChapter[]>
	hasEdits: ComputedRef<boolean>
	created: Ref<string | null>
}

const hasTitle = (title: string): boolean => Boolean(title.trim())

/** The chapters worth creating: a title or at least one titled lesson. */
export function chaptersToCreate(chapters: DraftChapter[]): DraftChapter[] {
	return chapters
		.map((chapter) => ({
			title: chapter.title.trim(),
			lessons: chapter.lessons.map((title) => title.trim()).filter(hasTitle),
		}))
		.filter((chapter) => chapter.title || chapter.lessons.length)
}

function blankCourse(currency?: string): Partial<LMSCourse> {
	const thumbnail = shuffleThumbnail()
	return {
		title: '',
		short_introduction: '',
		description: '',
		category: undefined,
		image: undefined,
		card_gradient: thumbnail.color as LMSCourse['card_gradient'],
		icon: thumbnail.icon,
		published: 0,
		paid_course: 0,
		enable_certification: 0,
		paid_certificate: 0,
		currency,
	}
}

async function createOutline(
	course: string,
	chapters: DraftChapter[]
): Promise<void> {
	const { call } = useFrappe()
	for (const chapter of chaptersToCreate(chapters)) {
		const { message: created } = await call.post<{ message: { name: string } }>(
			'lms.lms.lessons.editing.upsert_chapter',
			{ course, title: chapter.title || __('Untitled chapter') }
		)
		for (const title of chapter.lessons) {
			await call.post('lms.lms.lessons.editing.create_lesson', {
				chapter: created.name,
				title,
			})
		}
	}
}

/**
 * A course that exists only on the page until its first save. It offers the
 * same form the course overview edits, so the overview renders it unchanged.
 */
export function useCourseDraft(
	instructor: string | null,
	onCreated?: (name: string) => void,
	/** The primary currency a new course is priced in. */
	currency?: string
): CourseDraft {
	const doc = reactive(blankCourse(currency))
	const instructors = ref<string[]>(instructor ? [instructor] : [])
	const relatedCourses = ref<string[]>([])
	const meta = reactive<CourseFormMeta>({ description: '', keywords: '' })
	const draftChapters = ref<DraftChapter[]>([{ title: '', lessons: [''] }])
	const { call } = useFrappe()

	async function create(): Promise<string> {
		const fields = { ...toRaw(doc) } as Record<string, unknown>
		sanitizeStringFields(fields)
		const { message: course } = await call.post<{ message: LMSCourse }>(
			'frappe.client.insert',
			{
				doc: {
					...fields,
					doctype: 'LMS Course',
					people: instructors.value.map((member) => ({
						member,
						role: 'Editor',
					})),
					related_courses: relatedCourses.value.map((name) => ({
						course: name,
					})),
				},
			}
		)
		if (meta.description || meta.keywords) {
			updateMetaInfo('courses', course.name, meta)
		}
		// The course exists now: a failed chapter must not keep the draft open,
		// or saving again would create the course twice.
		await createOutline(course.name, draftChapters.value).catch(() =>
			toast.error(__('The course was created, but some chapters were not.'))
		)
		return course.name
	}

	const draft = useDraftRecord({
		missingFields: computed(() =>
			missingCourseFields({ doc, instructors: instructors.value })
		),
		snapshot: () => [
			doc,
			instructors.value,
			relatedCourses.value,
			meta,
			draftChapters.value,
		],
		create,
		failureMessage: __('Could not create the course'),
		onCreated,
	})
	const resource = reactive({
		doc,
		setValue: { loading: draft.saving },
	}) as unknown as Resource<LMSCourse | null>

	const form: CourseDraft = {
		...draft,
		resource,
		instructors,
		evaluator: ref(''),
		relatedCourses,
		meta,
		markDirty: () => {},
		isDirty: ref(true),
		// A course not made yet has no name to be renamed from.
		setAside: () => {},
		draftChapters,
	}
	provide(COURSE_FORM, form)
	return form
}
