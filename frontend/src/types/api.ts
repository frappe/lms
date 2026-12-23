import type { CloudContext } from '@frappe/cloud-sdk'
import type { Ref } from 'vue'
import type { LMSCourse } from './lms/LMSCourse'
import type { LMSBatch } from './lms/LMSBatch'
import type { EvaluatorSchedule } from './lms/EvaluatorSchedule'

export interface UserInfo {
	name: string
	full_name?: string
	first_name?: string
	last_name?: string
	email?: string
	username?: string
	user_image?: string
	open_to?: 'Work' | 'Hiring' | string
}

export interface SessionUser {
	data?: UserInfo & {
		is_moderator?: boolean
		is_instructor?: boolean
		is_evaluator?: boolean
		is_student?: boolean
		is_system_manager?: boolean
		is_learner_only?: boolean
		is_fc_site?: boolean
		cloud_settings?: CloudContext
		roles?: string[]
		has_lms_role?: boolean
		can_create_course?: boolean
		can_create_batch?: boolean
		can_create_program?: boolean
		can_review_assessments?: boolean
		can_grade_assignments?: boolean
		can_publish?: boolean
		can_author_assessments?: boolean
		can_manage_settings?: boolean
		can_manage_learning?: boolean
		can_manage_members?: boolean
		can_manage_all_records?: boolean
		can_set_availability?: boolean
		can_list_all_batches?: boolean
	}
}

// `name` is the user ID, sent only to the instructor themselves: it is the
// login email on sites older than Frappe v17.
export interface CourseInstructorInfo extends Omit<UserInfo, 'name'> {
	name?: string
	instructor?: string
	bio?: string | null
}

export interface Membership {
	name?: string
	member?: string
	progress?: number
	current_lesson?: string
	purchased_certificate?: 0 | 1 | boolean
	certificate?: string
}

/** Another user as staff and learners see them: never their ID or email. */
export type PublicUser = Pick<UserInfo, 'username' | 'full_name' | 'user_image'>

export interface CourseDetails
	extends Omit<LMSCourse, 'instructors' | 'rating' | 'evaluator'> {
	price?: string
	current_lesson?: string
	instructors: CourseInstructorInfo[]
	evaluator?: PublicUser | null
	membership?: Membership | null
	/** The course's author rule, as the server answers it for this caller. */
	can_edit?: boolean
	/** A course built with AI: how many of each AI part it has. */
	rating?: string
	rating_count?: number
	quiz_count?: number
}

export interface BatchDetails extends Omit<LMSBatch, 'instructors'> {
	instructors: CourseInstructorInfo[]
	student_count?: number
	is_student?: boolean
	/** False once the batch has started and takes no more enrolments. */
	accept_enrollments?: boolean
	batch_details_raw?: string
	/** A listed instructor of this batch, or a Moderator: the server refuses
	 * instructor-list changes from anyone else, a tagged evaluator included. */
	can_change_instructors?: boolean
	can_manage_assessments?: boolean
	/** Its owner or a Moderator: only they delete the batch. */
	can_delete?: boolean
	/** Set once a batch with late enrolment has started: the last day to enroll. */
	enrollment_closes_on?: string
}

export interface CourseReviewInfo {
	name: string
	creation: string
	rating: number
	review?: string
	owner_details: UserInfo
}

/** The signed-in member's own review, as stored: `rating` is 0–1. */
export interface OwnCourseReview {
	name: string
	rating: number
	review?: string
}

export interface OutlineLesson {
	name: string
	title: string
	number: string
	icon?: string
	is_complete?: boolean
	locked?: 0 | 1
}

export interface OutlineChapter {
	name: string
	title: string
	idx: number
	is_scorm_package?: 0 | 1
	scorm_package?: { file_name: string; file_size: number } | null
	/** Authors only: the package's extraction state, and why it failed. */
	scorm_status?: 'Processing' | 'Ready' | 'Failed' | 'Missing'
	scorm_error?: string | null
	lessons?: OutlineLesson[]
}

export interface CertificationInfo {
	title?: string | null
	has_evaluator?: boolean
	// The evaluator's login email, sent only to the evaluator themselves.
	evaluator?: string | null
	certificate?: {
		name: string
		template: string
		issue_date?: string
	} | null
	membership?: {
		purchased_certificate?: 0 | 1
		certificate?: string
	} | null
	paid_certificate?: 0 | 1
	can_book_evaluation?: boolean
}

export interface ChapterDetailInput {
	name?: string
	title?: string
	is_scorm_package?: 0 | 1
	/** The package's ZIP File, for the course's authors. */
	scorm_package?: {
		name?: string
		file_name?: string
		file_size?: number
	} | null
	scorm_status?: 'Processing' | 'Ready' | 'Failed' | 'Missing'
	scorm_error?: string | null
}

export interface CourseFormMeta {
	description: string
	keywords: string
}

/** The course a page loaded, as its tabs and forms read it. */
export interface CourseRecord {
	data: CourseDetails | null
	error?: unknown
	reload(): unknown
}

export interface CourseFormContext {
	/** The course being edited; fields read and write `doc`. */
	resource: { doc: LMSCourse | null; error?: unknown; reload?: () => unknown }
	instructors: Ref<string[]>
	/** The evaluator's username, for display; the Graders in People decide it. */
	evaluator: Ref<string>
	relatedCourses: Ref<string[]>
	meta: CourseFormMeta
	markDirty: () => void
	isDirty?: Ref<boolean>
	/** Ring the empty required fields: Save is hovered, or a save had gaps. */
	showRequired?: Ref<boolean>
	isMissing?: (key: string) => boolean
	/** Drops unsaved edits and reloads the stored course. */
	discardChanges?: () => void
	/** Set only before a new course's first save: the outline to create with it. */
	draftChapters?: Ref<{ title: string; lessons: string[] }[]>
}

export interface EvaluatorCalendar {
	name?: string
	enable: 0 | 1
	calendar_name: string
	push_to_google_calendar: 0 | 1
	is_authorized: boolean
	connected: boolean
}

// lms.lms.evaluations.availability.get_evaluator_details, also returned by save_evaluator_availability.
export interface EvaluatorDetails {
	slots: Pick<
		EvaluatorSchedule,
		'evaluator' | 'schedule' | 'unavailable_from' | 'unavailable_to'
	>
	calendar: EvaluatorCalendar | null
	google_enabled: boolean
	can_configure_google: boolean
	timezone: string
	evaluation_invites: boolean
	can_configure_invites: boolean
}

export type AssessmentDoctype =
	| 'LMS Quiz'
	| 'LMS Assignment'
	| 'LMS Programming Exercise'

export interface AssessmentAuthor {
	username: string
	full_name: string
	user_image: string | null
}

/** Response of lms.lms.access.assessment.get_assessment_authors. */
export interface AssessmentAuthorsInfo {
	authors: AssessmentAuthor[]
	can_edit: boolean
}

export type ShareAccessLevel = 'read' | 'write'

export interface SharedPerson {
	username: string
	full_name: string
	user_image: string | null
	access: ShareAccessLevel
}

/** Response of lms.lms.access.assessment.get_assessment_access and set_assessment_access. */
export interface AssessmentAccess {
	general_access: 'Restricted' | 'All staff'
	people: SharedPerson[]
	can_share: boolean
}
