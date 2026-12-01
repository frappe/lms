// The route table lives in its own module, separate from router.js, so it can
// be imported without pulling in frappe-ui or the pinia stores that router.js
// wires up around it (the beforeEach guard, the persona check). That keeps
// tests able to assert against the REAL route table via `createRouter` with a
// memory history, rather than a copy that could drift from what router.js
// actually registers.
export const routes = [
	{
		path: '/',
		name: 'Home',
		component: () => import('@/pages/Home/Home.vue'),
	},
	{
		path: '/courses',
		name: 'Courses',
		component: () => import('@/pages/Courses/Courses.vue'),
		// A static segment, so vue-router scores it above the sibling
		// '/courses/:courseName' and it wins. The trade: a course whose
		// docname is literally `import` becomes unreachable, as '/courses/new'
		// below does for one named `new`.
		children: [
			{
				path: 'import',
				name: 'CourseImport',
				component: () => import('@/pages/Forms/CourseImportForm.vue'),
			},
		],
	},
	{
		path: '/courses/new',
		name: 'NewCourse',
		component: () => import('@/pages/Courses/NewCoursePage.vue'),
	},
	{
		path: '/courses/:courseName',
		name: 'CourseDetail',
		component: () => import('@/pages/Courses/CourseDetail.vue'),
		props: true,
		children: [
			{
				path: 'chapter/:chapterName',
				name: 'ChapterForm',
				component: () => import('@/pages/Forms/ChapterForm.vue'),
				props: true,
			},
			{
				path: 'enrollment/new',
				name: 'NewCourseEnrollment',
				component: () =>
					import('@/pages/Forms/CourseEnrollmentForm.vue'),
				props: true,
			},
		],
	},
	{
		path: '/courses/:courseName/learn/:chapterNumber-:lessonNumber',
		name: 'Lesson',
		component: () => import('@/pages/Lesson.vue'),
		props: true,
	},
	{
		path: '/courses/:courseName/certification',
		name: 'CourseCertification',
		component: () => import('@/pages/Courses/CourseCertification.vue'),
		props: true,
	},
	{
		path: '/courses/:courseName/learn/:chapterName',
		name: 'SCORMChapter',
		component: () => import('@/pages/SCORMChapter.vue'),
		props: true,
	},
	{
		path: '/batches',
		name: 'Batches',
		component: () => import('@/pages/Batches/Batches.vue'),
	},
	{
		path: '/batches/new',
		name: 'NewBatch',
		component: () => import('@/pages/Batches/NewBatchPage.vue'),
	},
	{
		path: '/batches/details/:batchName',
		redirect: (to) => `/batches/${to.params.batchName}`,
	},
	{
		path: '/batches/:batchName',
		name: 'BatchDetail',
		component: () => import('@/pages/Batches/BatchDetail.vue'),
		props: true,
		children: [
			{
				path: 'certificates',
				name: 'BulkCertificates',
				component: () =>
					import('@/pages/Forms/BulkCertificatesForm.vue'),
				props: true,
			},
			// `new` is hard-coded rather than a :param (design doc Q3): neither
			// form has an edit mode, so `new` is the only value the param could
			// ever take.
			{
				path: 'live-class/new',
				name: 'NewLiveClass',
				component: () => import('@/pages/Forms/LiveClassForm.vue'),
				props: true,
			},
			{
				path: 'announcement/new',
				name: 'NewAnnouncement',
				component: () => import('@/pages/Forms/AnnouncementForm.vue'),
				props: true,
			},
			{
				path: 'course/new',
				name: 'NewBatchCourse',
				component: () => import('@/pages/Forms/BatchCourseForm.vue'),
				props: true,
			},
			{
				path: 'assessment/new',
				name: 'NewAssessment',
				component: () => import('@/pages/Forms/AssessmentForm.vue'),
				props: true,
			},
			{
				path: 'student/new',
				name: 'NewBatchStudent',
				component: () => import('@/pages/Forms/BatchStudentForm.vue'),
				props: true,
			},
			{
				path: 'email-template/new',
				name: 'NewBatchEmailTemplate',
				component: () => import('@/pages/Forms/EmailTemplateForm.vue'),
				props: true,
			},
		],
	},
	{
		path: '/billing/:type/:name',
		name: 'Billing',
		component: () => import('@/pages/Billing.vue'),
		props: true,
		meta: { requiresLogin: true },
	},
	{
		path: '/statistics',
		name: 'Statistics',
		component: () => import('@/pages/Statistics.vue'),
	},
	{
		path: '/skills',
		name: 'Goals',
		component: () => import('@/pages/Goals/Goals.vue'),
	},
	{
		path: '/skills/:goal',
		name: 'GoalBuilder',
		component: () => import('@/pages/Goals/GoalBuilder.vue'),
		props: true,
	},
	{
		path: '/readiness',
		name: 'Readiness',
		component: () => import('@/pages/Goals/Readiness.vue'),
	},
	// Home lists what someone is learning; old links to the list land there.
	{
		path: '/my-learning',
		redirect: { name: 'Home' },
	},
	{
		path: '/my-learning/:goal',
		name: 'GoalSession',
		component: () => import('@/pages/Goals/GoalSession.vue'),
		props: true,
	},
	{
		path: '/user/:username',
		name: 'Profile',
		component: () => import('@/pages/Profile.vue'),
		props: true,
		redirect: { name: 'ProfileAbout' },
		children: [
			{
				name: 'ProfileAbout',
				path: '',
				component: () => import('@/pages/ProfileAbout.vue'),
			},
			{
				name: 'ProfileCertificates',
				path: 'certificates',
				component: () => import('@/pages/ProfileCertificates.vue'),
			},
			{
				name: 'ProfileRoles',
				path: 'roles',
				component: () => import('@/pages/ProfileRoles.vue'),
			},
			{
				name: 'ProfileEvaluator',
				path: 'slots',
				component: () => import('@/pages/ProfileEvaluator.vue'),
			},
			{
				name: 'ProfileEvaluationSchedule',
				path: 'schedule',
				component: () =>
					import('@/pages/ProfileEvaluationSchedule.vue'),
			},
			{
				name: 'ProfileEditForm',
				path: 'edit',
				component: () => import('@/pages/Forms/ProfileEditForm.vue'),
				props: true,
			},
		],
	},
	{
		path: '/job-openings',
		name: 'Jobs',
		component: () => import('@/pages/Jobs.vue'),
	},
	{
		path: '/job-openings/:job',
		name: 'JobDetail',
		component: () => import('@/pages/JobDetail.vue'),
		props: true,
	},
	{
		path: '/job-openings/:job/applications',
		name: 'JobApplications',
		component: () => import('@/pages/JobApplications.vue'),
		props: true,
	},
	{
		path: '/job-opening/:jobName/edit',
		name: 'JobForm',
		component: () => import('@/pages/Forms/JobForm.vue'),
		props: true,
	},
	{
		path: '/certified-participants',
		name: 'CertifiedParticipants',
		component: () => import('@/pages/CertifiedParticipants.vue'),
		meta: { requiresLogin: true },
	},
	{
		path: '/quizzes',
		name: 'Quizzes',
		component: () => import('@/pages/Quizzes.vue'),
	},
	{
		path: '/quizzes/submissions',
		name: 'QuizSubmissions',
		component: () => import('@/pages/QuizSubmissions.vue'),
	},
	{
		path: '/quizzes/questions',
		name: 'Questions',
		component: () => import('@/pages/Questions.vue'),
	},
	{
		// A quiz has no name until its mandatory fields are filled, so this route
		// has no param.
		path: '/quizzes/new',
		name: 'NewQuiz',
		component: () => import('@/pages/Forms/QuizForm.vue'),
	},
	{
		// The `edit/` prefix is mandatory. A docname is generate_slug(title), so a
		// quiz titled "Questions" would be shadowed by the static /quizzes/questions
		// above; vue-router scores static over param.
		path: '/quizzes/edit/:quizID',
		name: 'QuizForm',
		component: () => import('@/pages/Forms/QuizForm.vue'),
		props: true,
	},
	{
		path: '/quiz/:quizID',
		name: 'QuizPage',
		component: () => import('@/pages/QuizPage.vue'),
		props: true,
		meta: { requiresLogin: true },
	},
	{
		path: '/quiz-submission/:submission',
		name: 'QuizSubmission',
		component: () => import('@/pages/QuizSubmission.vue'),
		props: true,
	},
	{
		// Links made before the rebuild. A bare `:quizID` never swallows the static
		// siblings above: vue-router scores a fixed segment higher whatever the order.
		path: '/quizzes/:quizID',
		redirect: (to) => `/quizzes/edit/${to.params.quizID}`,
	},
	{
		// The per-question page is gone; a question is edited inside its quiz now.
		path: '/quizzes/:quizID/question/:questionName',
		redirect: (to) => `/quizzes/edit/${to.params.quizID}`,
	},
	{
		// The per-quiz submissions page is now the cross-quiz list, scoped by filter.
		path: '/quiz-submissions/:quizID',
		redirect: (to) => ({
			name: 'QuizSubmissions',
			params: {},
			query: { quiz: String(to.params.quizID) },
		}),
	},
	{
		path: '/programs',
		name: 'Programs',
		component: () => import('@/pages/Programs/Programs.vue'),
		meta: { requiresLogin: true },
		children: [
			{
				// `/edit` is mandatory, not stylistic. A bare `:programName` child
				// would produce a path byte-identical to the sibling ProgramDetail
				// route below with the same match score; vue-router keeps both and
				// serves whichever was registered first — this one — which would
				// silently break every student-facing program link.
				path: ':programName/edit',
				name: 'ProgramForm',
				component: () => import('@/pages/Forms/ProgramForm.vue'),
				props: true,
			},
			{
				// Nested for the same reason `/edit` is, plus one of its own: the
				// student list keeps its selected tab in a local ref, and staying a
				// child is what keeps that list mounted so cancelling lands back on
				// the tab the student opened this from.
				path: ':programName/enroll',
				name: 'ProgramEnrollment',
				component: () =>
					import('@/pages/Programs/ProgramEnrollment.vue'),
				props: true,
			},
		],
	},
	{
		path: '/programs/:programName',
		name: 'ProgramDetail',
		component: () => import('@/pages/Programs/ProgramDetail.vue'),
		props: true,
	},
	{
		path: '/assignments',
		name: 'Assignments',
		component: () => import('@/pages/Assignments.vue'),
		children: [
			{
				// An assignment has no docname until it is written, so the
				// create form takes no param; AssignmentForm's own default
				// stands in for one.
				path: 'new',
				name: 'NewAssignment',
				component: () => import('@/pages/Forms/AssignmentForm.vue'),
			},
			{
				// `edit/` is load-bearing: docnames are title slugs, so a bare
				// /assignments/:assignmentID for "Submissions" would lose to the
				// static /assignments/submissions route.
				path: 'edit/:assignmentID',
				name: 'AssignmentForm',
				component: () => import('@/pages/Forms/AssignmentForm.vue'),
				props: true,
			},
		],
	},
	{
		path: '/assignments/submissions',
		name: 'AssignmentSubmissions',
		component: () => import('@/pages/AssignmentSubmissions.vue'),
	},
	{
		// Keeps :assignmentID because :submissionName is `new` on a first
		// attempt, with no submission to read the assignment from.
		path: '/assignment-submission/:assignmentID/:submissionName',
		name: 'AssignmentSubmission',
		component: () => import('@/pages/AssignmentSubmission.vue'),
		props: true,
		meta: { requiresLogin: true },
	},
	{
		path: '/assignment-submissions',
		redirect: (to) => {
			const { assignmentID, ...rest } = to.query
			return {
				name: 'AssignmentSubmissions',
				query: assignmentID
					? { ...rest, assignment: assignmentID }
					: rest,
			}
		},
	},
	{
		// The form's old address. A bare `:assignmentID` never swallows the
		// static siblings above: vue-router scores a fixed segment higher
		// whatever the registration order.
		path: '/assignments/:assignmentID',
		redirect: (to) => ({
			name: 'AssignmentForm',
			params: { assignmentID: to.params.assignmentID },
			query: to.query,
		}),
	},
	{
		path: '/setup',
		name: 'Setup',
		component: () => import('@/pages/Setup.vue'),
	},
	{
		path: '/persona',
		redirect: { name: 'Setup' },
	},
	{
		path: '/programming-exercises',
		name: 'ProgrammingExercises',
		component: () =>
			import('@/pages/ProgrammingExercises/ProgrammingExercises.vue'),
	},
	{
		// A page rather than a child of the list: the form is not drawn over
		// the list any more, so it has no parent to render inside.
		path: '/programming-exercises/new',
		name: 'NewProgrammingExercise',
		component: () => import('@/pages/Forms/ProgrammingExerciseForm.vue'),
	},
	{
		// See the assignment form above: an exercise is named from its title
		// too, so the segment is needed here for the same reason.
		path: '/programming-exercises/edit/:exerciseID',
		name: 'ProgrammingExerciseForm',
		component: () => import('@/pages/Forms/ProgrammingExerciseForm.vue'),
		props: true,
	},
	{
		path: '/programming-exercises/submissions',
		name: 'ProgrammingExerciseSubmissions',
		component: () =>
			import(
				'@/pages/ProgrammingExercises/ProgrammingExerciseSubmissions.vue'
			),
		props: true,
	},
	{
		// Outside the plural namespace for the same reason its assignment
		// counterpart is, and it keeps :exerciseID for the same reason too.
		path: '/programming-exercise-submission/:exerciseID/:submissionID',
		name: 'ProgrammingExerciseSubmission',
		component: () =>
			import(
				'@/pages/ProgrammingExercises/ProgrammingExerciseSubmission.vue'
			),
		props: true,
	},
	{
		path: '/programming-exercises/:exerciseID/submission/:submissionID',
		redirect: (to) => ({
			name: 'ProgrammingExerciseSubmission',
			params: {
				exerciseID: to.params.exerciseID,
				submissionID: to.params.submissionID,
			},
			query: to.query,
		}),
	},
	{
		path: '/data-import',
		name: 'DataImportList',
		component: () => import('@/pages/DataImports.vue'),
	},
	{
		// No doctype opens a new import whose first step asks for one.
		path: '/data-import/doctype/:doctype?',
		name: 'NewDataImport',
		component: () => import('@/pages/DataImport.vue'),
		props: true,
	},
	{
		path: '/data-import/:importName',
		name: 'DataImport',
		component: () => import('@/pages/DataImport.vue'),
		props: true,
	},
	// The You tab. Only the phone layout offers it — the desk sidebar already
	// shows everything on it — but it is an ordinary route, so it answers a cold
	// deep link with no bar mounted the same way it answers a tap.
	{
		path: '/you',
		name: 'MobileYou',
		component: () => import('@/pages/MobileYou.vue'),
	},
	// The only thing under '/settings' with an address. Settings itself is the
	// desktop dialog, which floats over whatever page the URL points at and has
	// no route of its own — an LMS is not configured with a thumb, so there are
	// no phone settings pages for this to sit beside any more.
	//
	// The path is kept because it reads correctly and Members.vue opens the form
	// by NAME, not by path, so nothing depends on the prefix resolving;
	// '/settings' and '/settings/:item' now fall through to NotFound.
	{
		path: '/settings/users/:memberID',
		name: 'MemberForm',
		component: () => import('@/pages/Forms/MemberForm.vue'),
		props: true,
	},
	{
		path: '/:pathMatch(.*)*',
		name: 'NotFound',
		component: () => import('@/pages/NotFound.vue'),
	},
]
