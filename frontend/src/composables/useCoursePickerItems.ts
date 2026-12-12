import { computed, ref } from 'vue'
import { useFrappeGetCall } from '@/data'
import type { PickerItem } from '@/components/InlineEdit/PickerDialog.vue'
import { courseIcon, hasCourseIcon } from '@/utils/courseIcons'
import { courseGradient, courseTint } from '@/utils/courseTints'

export interface CourseRow {
	name: string
	title: string
	category?: string | null
	lessons?: number
	enrollments?: number
	rating?: string | number | null
	card_gradient?: string | null
	icon?: string | null
	image?: string | null
}

const compact = new Intl.NumberFormat(undefined, {
	notation: 'compact',
	maximumFractionDigits: 1,
})

const countLabel = (count: number | undefined, one: string, many: string) =>
	count == 1 ? __(one) : __(many).format(compact.format(count || 0))

const toItem = (
	course: CourseRow,
	suggestedCategory?: string | null
): PickerItem => ({
	value: course.name,
	title: course.title,
	meta: [
		course.category || '',
		countLabel(course.lessons, '1 lesson', '{0} lessons'),
		countLabel(course.enrollments, '1 learner', '{0} learners'),
	].filter(Boolean),
	rating: Number(course.rating)
		? Number(Number(course.rating).toFixed(1))
		: null,
	tint: hasCourseIcon(course.icon)
		? courseTint(course.card_gradient)
		: courseGradient(course.card_gradient),
	icon: hasCourseIcon(course.icon) ? courseIcon(course.icon) : undefined,
	image: course.image,
	category: course.category,
	suggested:
		Boolean(suggestedCategory) && course.category === suggestedCategory,
})

/** Published courses as picker rows, with the given category suggested first. */
export function useCoursePickerItems(
	exclude: () => string[],
	suggestedCategory: () => string | null | undefined
) {
	// Fetched on the first load() only.
	const wanted = ref<boolean>(false)
	const courses = useFrappeGetCall<{ message: CourseRow[] }>(
		() => (wanted.value ? 'lms.lms.catalog.courses.get_courses' : null),
		{
			filters: { published: 1 },
			order_by: 'title asc',
			limit_page_length: 120,
		},
		undefined,
		undefined,
		'POST'
	)
	const rows = computed<CourseRow[]>(() => courses.data.value?.message ?? [])

	const items = computed<PickerItem[]>(() =>
		rows.value
			.filter((course) => !exclude().includes(course.name))
			.map((course) => toItem(course, suggestedCategory()))
	)

	const byName = computed<Record<string, CourseRow>>(() =>
		Object.fromEntries(rows.value.map((course) => [course.name, course]))
	)

	const categories = computed<string[]>(
		() =>
			[
				...new Set(items.value.map((item) => item.category).filter(Boolean)),
			].sort() as string[]
	)

	const load = (): void => {
		wanted.value = true
	}

	return { items, categories, byName, load }
}
