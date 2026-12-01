// Labels the `icon` the server derives from lesson content (get_lesson_icon).
const KIND_LABELS: Record<string, () => string> = {
	'icon-youtube': () => __('Video'),
	'icon-quiz': () => __('Quiz'),
	'icon-assignment': () => __('Assignment'),
	'icon-code': () => __('Programming exercise'),
	'icon-list': () => __('Reading'),
	'icon-lumi': () => __('Lesson with Lumi'),
	'icon-roleplay': () => __('Role-play'),
	'icon-scenario': () => __('Scenario'),
	'icon-check': () => __('Check'),
	'icon-finish': () => __('Finish'),
}

export const lessonKindLabel = (icon?: string | null): string =>
	icon && KIND_LABELS[icon] ? KIND_LABELS[icon]() : ''

// The lucide class for each lesson kind, as the course outline shows it.
const KIND_ICONS: Record<string, string> = {
	'icon-youtube': 'lucide-monitor-play',
	'icon-quiz': 'lucide-help-circle',
	'icon-assignment': 'lucide-notebook-pen',
	'icon-code': 'lucide-square-code',
	'icon-lumi': 'lucide-sparkles',
	'icon-roleplay': 'lucide-messages-square',
	'icon-scenario': 'lucide-signpost',
	'icon-check': 'lucide-circle-check',
	'icon-finish': 'lucide-flag',
}

export const lessonKindIcon = (icon?: string | null): string | null =>
	(icon && KIND_ICONS[icon]) || null
