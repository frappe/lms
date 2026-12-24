export interface LessonPayload {
	locked?: boolean
	is_scorm_package?: boolean
	chapter_name?: string
	membership?: { progress?: number } | null
	content?: string | null
	instructor_content?: string | null
	[key: string]: any
}

export interface OutlineChapter {
	lessons?: {
		number: string
		title?: string
		locked?: boolean
		icon?: string | null
	}[]
}

export interface LessonProps {
	courseName: string
	chapterNumber: string
	lessonNumber: string
}
