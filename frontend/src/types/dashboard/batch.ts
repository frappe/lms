import type { FeedbackSummary, PeriodCounts } from '@/types/dashboard/common'

export type BatchFilter =
	| 'on_track'
	| 'behind'
	| 'at_risk'
	| 'not_started'
	| 'completed'
	| 'certified'
	| 'started'
	| 'evaluation_requested'
	| 'no_evaluation'

export type BatchState = 'upcoming' | 'live' | 'ended'

export interface BatchTimeline {
	state: BatchState
	start_date: string
	evaluation_end_date: string | null
}

export interface BatchFunnel {
	enrolled: number
	started: number
	completed: number
	evaluation_requested: number
	certified: number
}

export interface BatchClassAttendance {
	name: string
	title: string
	date: string
	time: string | null
	attended: number
}

export interface BatchAttendance {
	held: number
	rate: number | null
	classes: BatchClassAttendance[]
}

// One reading per week, oldest first.
export interface BatchWeeklyTrends {
	enrollments: number[]
	certificates: number[]
	lessons_completed: number[]
	// Students who completed no lesson that week, of those enrolled by then.
	idle: number[]
}

export interface BatchDashboardStats {
	enrolled: number
	seat_count: number
	timeline: BatchTimeline
	counts: Record<BatchFilter, number>
	funnel: BatchFunnel
	attendance: BatchAttendance
	evaluations: { scheduled: number; passed: number }
	feedback: FeedbackSummary
	deltas: {
		enrollments: PeriodCounts
		certificates: PeriodCounts
	}
	weekly: BatchWeeklyTrends
}
