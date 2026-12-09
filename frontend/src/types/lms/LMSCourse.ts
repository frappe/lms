import { ChapterReference } from './ChapterReference'
import { CourseInstructor } from './CourseInstructor'
import { LMSPrice } from './LMSPrice'
import { LMSRoleAssignment } from './LMSRoleAssignment'
import { RelatedCourses } from './RelatedCourses'

export interface LMSCourse {
	creation: string
	name: string
	modified: string
	owner: string
	modified_by: string
	docstatus: 0 | 1 | 2
	parent?: string
	parentfield?: string
	parenttype?: string
	idx?: number
	/**	Title : Data	*/
	title: string
	/**	Description : Text Editor	*/
	description: string
	/**	Published : Check	*/
	published?: 0 | 1
	/**	Video Embed Link : Data	*/
	video_link?: string
	/**	Short Introduction : Small Text	*/
	short_introduction: string
	/**	Disable Self Learning : Check	*/
	disable_self_learning?: 0 | 1
	/**	Enforce Lesson Completion : Check	*/
	enforce_lesson_completion?: 0 | 1
	/**	Preview Image : Attach Image	*/
	image?: string
	/**	Tags : Data	*/
	tags?: string
	/**	Upcoming : Check	*/
	upcoming?: 0 | 1
	/**	Chapters : Table - Chapter Reference	*/
	chapters?: ChapterReference[]
	/**	Instructors : Table MultiSelect - Course Instructor	*/
	instructors: CourseInstructor[]
	/**	People : Table - LMS Role Assignment	*/
	people?: LMSRoleAssignment[]
	/**	Certificate : Check	*/
	enable_certification?: 0 | 1
	/**	Evaluation : Check	*/
	evaluation?: 0 | 1
	/**	Maximum Evaluations : Int	*/
	max_evaluations?: number
	/**	Related Courses : Table - Related Courses	*/
	related_courses?: RelatedCourses[]
	/**	Status : Select	*/
	status?: 'In Progress' | 'Under Review' | 'Approved'
	/**	Currency : Link - Currency	*/
	currency?: string
	/**	Paid Course : Check	*/
	paid_course?: 0 | 1
	/**	Amount : Currency	*/
	course_price?: number
	/**	Subsidized Pricing : Check	*/
	enable_country_prices?: 0 | 1
	/**	Country Prices : Table - LMS Price	*/
	prices?: LMSPrice[]
	/**	Published On : Date	*/
	published_on?: string
	/**	Featured : Check	*/
	featured?: 0 | 1
	/**	Category : Link - LMS Category	*/
	category?: string
	/**	Enrollments : Int	*/
	enrollments?: number
	/**	Lessons : Int	*/
	lessons?: number
	/**	Rating : Data	*/
	rating?: string
	/**	Paid Certificate : Check	*/
	paid_certificate?: 0 | 1
	/**	Evaluator : Link - Evaluator Schedule	*/
	evaluator?: string
	/**	Color : Select	*/
	card_gradient?:
		| 'Red'
		| 'Blue'
		| 'Green'
		| 'Amber'
		| 'Cyan'
		| 'Orange'
		| 'Pink'
		| 'Purple'
		| 'Teal'
		| 'Violet'
		| 'Yellow'
		| 'Gray'
	/**	Icon : Data	*/
	icon?: string
	/**	Timezone : Data	*/
	timezone?: string
	/**	Notification Sent : Check	*/
	notification_sent?: 0 | 1
	/**	Built With AI : Check	*/
	built_with_ai?: 0 | 1
	/**	Estimated Minutes : Int	*/
	estimated_minutes?: number
	/**	Require a Passing Score : Check	*/
	require_passing_score?: 0 | 1
	/**	Passing Score : Percent	*/
	passing_score?: number
}
