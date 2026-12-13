import Plyr from 'plyr'
import 'plyr/dist/plyr.css'
import { guardPlayerSkips } from '@/utils/videoSkipGuard'

const PLAYER_READY_TIMEOUT = 8000

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

export const enablePlyr = async () => {
	await wait(500)

	const players = []
	const videoElements = document.getElementsByClassName('video-player')

	if (videoElements.length === 0) return players

	Array.from(videoElements).forEach((video) => {
		setupPlyrForVideo(video, players)
	})

	return players
}

const setupPlyrForVideo = (video, players) => {
	// Guard against double-initialisation. enablePlyr() runs on several triggers
	// (editor onChange, lesson render) and can race, so the same .video-player
	// element may be processed more than once; a second Plyr stacks a duplicate
	// player and you see two sets of controls. Reuse the existing instance.
	if (video.plyrInstance) {
		players.push(video.plyrInstance)
		return
	}

	const src = video.getAttribute('src')

	if (src) {
		const videoID = extractYouTubeId(src)
		video.setAttribute('data-plyr-embed-id', videoID)
	}

	// No 'play-large' (the big centre overlay): it duplicates the control-bar
	// play/pause: the overlay persists while paused and the bar shows on hover,
	// which reads as two pause buttons. The video stays click-to-play.
	let controls = [
		'play',
		'progress',
		'current-time',
		'mute',
		'volume',
		'captions',
		'settings',
		'fullscreen',
	]

	const embed = video.closest('.embed-tool')
	const player = new Plyr(video, {
		youtube: { noCookie: true },
		controls: controls,
		settings: ['speed'],
		speed: { selected: 1, options: [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2] },
		i18n: playerLabels(),
	})

	const showPlayer = () => {
		clearTimeout(fallback)
		embed?.classList.remove('embed-tool--player-loading')
	}
	// Don't hide the player for good if `ready` never fires.
	const fallback = setTimeout(showPlayer, PLAYER_READY_TIMEOUT)
	player.on('ready', showPlayer)
	guardPlayerSkips(player)
	keepFocusInPlayer(player)
	video.plyrInstance = player
	players.push(player)
}

// Plyr's labels for the controls above; Plyr keeps its English for the rest.
export const playerLabels = () => ({
	play: __('Play'),
	pause: __('Pause'),
	seek: __('Seek'),
	seekLabel: __('{currentTime} of {duration}'),
	played: __('Played'),
	buffered: __('Buffered'),
	currentTime: __('Current time'),
	duration: __('Duration'),
	volume: __('Volume'),
	mute: __('Mute'),
	unmute: __('Unmute'),
	enableCaptions: __('Enable captions'),
	disableCaptions: __('Disable captions'),
	enterFullscreen: __('Enter fullscreen'),
	exitFullscreen: __('Exit fullscreen'),
	frameTitle: __('Player for {title}'),
	captions: __('Captions'),
	settings: __('Settings'),
	menuBack: __('Go back to previous menu'),
	speed: __('Speed'),
	normal: __('Normal'),
	disabled: __('Disabled'),
	enabled: __('Enabled'),
})

// Plyr's Space/K shortcuts only fire while focus is inside the player, but a
// click on the video (or on a control, in Safari) leaves focus on <body>.
const keepFocusInPlayer = (player) => {
	const { container } = player.elements
	if (!container) return
	container.setAttribute('tabindex', '-1')
	container.addEventListener('click', () => {
		if (container.contains(document.activeElement)) return
		container.focus({ preventScroll: true })
	})
}

const extractYouTubeId = (url) => {
	try {
		const parsedUrl = new URL(url)
		return (
			parsedUrl.searchParams.get('v') ||
			parsedUrl.pathname.split('/').pop()
		)
	} catch {
		return url.split('/').pop()
	}
}
