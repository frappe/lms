import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import type { Ref } from 'vue'
import { toast } from 'frappe-ui'
import { useFrappe, useFrappeCache, useRealtimeEvent } from '@/data'
import { applyLessonCompletion } from '@/data/queries/courses'
import type { LessonCompletion } from '@/data/queries/courses'
import { enablePlyr } from '@/utils'
import { useSettings } from '@/stores/settings'
import { completesByItsWork } from '@/utils/lessonKind'
import {
	isVideoComplete,
	resolveDwellSeconds,
	shouldStartDwellTimer,
} from '@/utils/lessonProgress'
import { allowSkipUpTo } from '@/utils/videoSkipGuard'
import {
	enableBunnyPlayers,
	isBunnyStreamSource,
} from '@/utils/bunnyStreamPlayer'
import {
	holdLessonCompletion,
	onLessonProgressMarked,
	releaseLessonCompletion,
} from '@/utils/markLessonProgress'
import type { MarkedLesson } from '@/utils/markLessonProgress'
import type { LessonPayload, LessonProps } from './types'

interface PlayerEvent {
	detail?: { code?: number; message?: string }
}

// The subset of Plyr (and its YouTube/Vimeo `embed`) this page drives. The
// Bunny Stream adapter has the same shape.
interface LessonPlayer {
	source: string
	currentTime: number
	duration: number
	embed: { seekTo: (seconds: number, allowSeekAhead: boolean) => void }
	on: (event: string, handler: (event: PlayerEvent) => void) => void
	play: () => void
	pause: () => void
	_lmsEndedAttached?: boolean
}

interface WatchedVideo {
	source: string
	watch_time: number
	duration?: number
}

type TrackedVideo = HTMLVideoElement & { _lmsEndedAttached?: boolean }

interface ProgressSources {
	lessonData: Ref<LessonPayload | undefined>
	user: { data?: unknown }
	reloadOutline: () => unknown
}

const cleanYouTubeUrl = (url: string): string => {
	if (!url) return url
	const urlObject = new URL(url)
	urlObject.searchParams.delete('t')
	return urlObject.toString()
}

/** Marks lesson progress (dwell timer, video end, realtime) and records video watch time. */
export function useLessonProgress(
	props: LessonProps,
	{ lessonData, user, reloadOutline }: ProgressSources
) {
	const { call } = useFrappe()
	const cache = useFrappeCache()
	const settings = useSettings()
	const lessonProgress = ref(0)
	const completedLesson = ref<string | null>(null)
	const plyrSources = ref<LessonPlayer[]>([])
	const timer = ref(0)
	let timerInterval: ReturnType<typeof setInterval> | undefined
	let progressSubmitting = false

	const isEnforcingVideo = () =>
		Boolean(Number(settings.settings?.data?.enforce_video_completion ?? 0))

	// The server waits for the video's watch time, and no player is here to report one.
	const videoFailedToLoad = () =>
		isEnforcingVideo() &&
		lessonData.value?.icon === 'icon-youtube' &&
		!plyrSources.value.length &&
		!document.querySelector('video')

	// Video-ended fires markProgress + trackVideoWatchDuration in parallel, and
	// trackVideoWatchDuration calls markProgress again. Without the in-flight
	// guard the two save_progress requests race and the second one fails with
	// TimestampMismatchError on LMS Enrollment.
	const markProgress = async () => {
		releaseLessonCompletion()
		if (progressSubmitting) return
		// Only enrolled students record progress: a moderator previewing has no
		// membership row, and would see a green tick that vanishes on refresh.
		if (
			!user.data ||
			!lessonData.value ||
			!lessonData.value.membership ||
			lessonData.value.progress
		)
			return
		progressSubmitting = true
		// Taken before sending: the realtime event of this very save can land first.
		const progressBefore = lessonProgress.value
		// The server completes an enforced-video lesson only from a recorded watch time.
		if (isEnforcingVideo()) await postWatchTime(watchedVideos()).catch(() => {})
		call
			.post<{ message: number }>('lms.lms.lessons.completion.save_progress', {
				lesson: lessonData.value.name,
				course: props.courseName,
			})
			.then(({ message: data }) => {
				lessonProgress.value = data
				// Reload here rather than waiting on the socket, so this page's own
				// completion unlocks the next lesson even where realtime is unavailable.
				reloadOutline()
				progressSubmitting = false
				// save_progress declines without an error while a quiz or an assignment
				// still holds the lesson back. Only a completion raises the progress.
				if (data > progressBefore)
					completedLesson.value = lessonData.value?.name
				else if (videoFailedToLoad())
					toast.warning(
						__(
							"This lesson's video did not load, so the lesson is not marked complete. Reload the page to try again."
						)
					)
			})
			.catch((err: unknown) => {
				progressSubmitting = false
				console.error(err)
			})
	}

	const postWatchTime = (videos: WatchedVideo[]): Promise<unknown> =>
		call.post(
			'lms.lms.doctype.lms_video_watch_duration.lms_video_watch_duration.track_video_watch_duration',
			{ lesson: lessonData.value?.name, videos }
		)

	const getVideoDetails = (): WatchedVideo[] =>
		Array.from(document.querySelectorAll('video')).map((video) => {
			if (isVideoComplete(video.currentTime, video.duration)) markProgress()
			return {
				source: video.src,
				watch_time: video.currentTime,
				duration: video.duration,
			}
		})

	const getPlyrSourceDetails = (): WatchedVideo[] =>
		plyrSources.value.map((source) => {
			if (isVideoComplete(source.currentTime, source.duration)) markProgress()
			return {
				source: cleanYouTubeUrl(source.source),
				watch_time: source.currentTime,
				duration: source.duration,
			}
		})

	const watchedVideos = (): WatchedVideo[] => [
		...getVideoDetails(),
		...getPlyrSourceDetails(),
	]

	const trackVideoWatchDuration = () => {
		if (!lessonData.value?.membership) return
		if (!Number(settings.settings?.data?.track_video_watch_time)) return
		postWatchTime(watchedVideos())
	}

	// A video watched to the end on an earlier visit has nothing left to end, so
	// resuming there counts as the ended event the enforced-video hold waits for.
	const completeIfWatched = (watchTime: number, duration: number): void => {
		if (isVideoComplete(watchTime, duration)) markProgress()
	}

	// Bunny reports its duration only with timeupdate, so at ready it is still 0.
	const completePlayerIfWatched = (player: LessonPlayer, watchTime: number) => {
		if (player.duration > 0)
			return completeIfWatched(watchTime, player.duration)
		let checked = false
		player.on('timeupdate', () => {
			if (checked || !(player.duration > 0)) return
			checked = true
			completeIfWatched(watchTime, player.duration)
		})
	}

	const resumePlyrVideo = (video: WatchedVideo): void => {
		plyrSources.value.forEach((plyrSource) => {
			plyrSource.on('ready', () => {
				if (plyrSource.source !== video.source) return
				allowSkipUpTo(plyrSource, video.watch_time)
				plyrSource.embed.seekTo(video.watch_time, true)
				plyrSource.play()
				plyrSource.pause()
				completePlayerIfWatched(plyrSource, video.watch_time)
			})
		})
	}

	const resumeVideo = (video: WatchedVideo): void => {
		document.querySelectorAll('video').forEach((element) => {
			if (element.src !== video.source) return
			const watchTime =
				video.watch_time < element.duration ? video.watch_time : 0
			allowSkipUpTo(element, video.watch_time)
			const resume = () => {
				element.currentTime = watchTime
				completeIfWatched(video.watch_time, element.duration)
			}
			if (element.readyState >= 1) resume()
			else element.addEventListener('loadedmetadata', resume)
		})
	}

	const attachVideoEndedListeners = () => {
		const onVideoEnded = () => {
			markProgress()
			trackVideoWatchDuration()
		}
		document.querySelectorAll<TrackedVideo>('video').forEach((video) => {
			if (video._lmsEndedAttached) return
			video.addEventListener('ended', onVideoEnded)
			video._lmsEndedAttached = true
		})
		plyrSources.value.forEach((plyrSource) => {
			if (plyrSource._lmsEndedAttached) return
			plyrSource.on('ended', onVideoEnded)
			plyrSource.on('statechange', (event) => {
				if (event.detail?.code === 0) onVideoEnded()
			})
			plyrSource._lmsEndedAttached = true
		})
	}

	const resumeVideos = () => {
		;(lessonData.value?.videos ?? []).forEach((video: WatchedVideo) => {
			const isPlyr =
				video.source.includes('youtube') ||
				video.source.includes('vimeo') ||
				isBunnyStreamSource(video.source)
			if (isPlyr) resumePlyrVideo(video)
			else resumeVideo(video)
		})
		attachVideoEndedListeners()
	}

	const startTimer = () => {
		// A second lesson load before the first clears its timer would orphan it,
		// and the orphan ignores the video hold.
		clearInterval(timerInterval)
		if (!lessonData.value?.membership) return
		if (completesByItsWork(lessonData.value?.icon)) return
		const dwell = resolveDwellSeconds(
			settings.settings?.data?.lesson_dwell_time
		)
		if (dwell === null) return
		timerInterval = setInterval(() => {
			timer.value++
			if (timer.value >= dwell) {
				clearInterval(timerInterval)
				markProgress()
			}
		}, 1000)
	}

	/** Starts the dwell timer and the video hooks of the lesson that just rendered. */
	const startLesson = async () => {
		startTimer()
		await nextTick()
		if (!plyrSources.value.length)
			plyrSources.value = [...(await enablePlyr()), ...enableBunnyPlayers()]
		const hasVideo =
			plyrSources.value.length > 0 || !!document.querySelector('video')
		// With enforcement on, a video lesson completes only by playing to the end;
		// markProgress releases the hold a quiz or assignment submit would hit.
		if (
			!shouldStartDwellTimer({
				hasVideo,
				enforceVideo: isEnforcingVideo(),
			})
		) {
			clearInterval(timerInterval)
			holdLessonCompletion()
		} else {
			releaseLessonCompletion()
		}
		// After the hold, so a video resumed at its end can release it.
		resumeVideos()
	}

	const reset = () => {
		plyrSources.value = []
		releaseLessonCompletion()
		clearInterval(timerInterval)
		timer.value = 0
	}

	// A quiz or an assignment marks its lesson through markLessonProgress(), so
	// this unlocks the next lesson even where realtime is unavailable.
	const onLessonMarked = (marked: MarkedLesson): void => {
		if (marked.course !== props.courseName) return
		if (
			marked.completed &&
			marked.chapterNumber === props.chapterNumber &&
			marked.lessonNumber === props.lessonNumber
		)
			completedLesson.value = lessonData.value?.name ?? null
		reloadOutline()
	}

	// A quiz or an assignment completes its lesson without touching this page's
	// save, so this event is the only signal that they unlocked the next lesson.
	useRealtimeEvent('update_lesson_progress', (data: LessonCompletion) => {
		if (data.course !== props.courseName) return
		lessonProgress.value = data.progress
		// Skip the ones the save above already reloaded for.
		if (data.lesson !== completedLesson.value)
			applyLessonCompletion(cache, data)
	})

	let stopListening: (() => void) | undefined
	onMounted(() => {
		startTimer()
		stopListening = onLessonProgressMarked(onLessonMarked)
	})
	onBeforeUnmount(() => {
		stopListening?.()
		clearInterval(timerInterval)
		releaseLessonCompletion()
		trackVideoWatchDuration()
	})

	return {
		lessonProgress,
		completedLesson,
		markProgress,
		trackVideoWatchDuration,
		startLesson,
		reset,
	}
}
