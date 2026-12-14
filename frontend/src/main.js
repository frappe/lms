import './index.css'
import translationPlugin, { loadTranslations } from './translation'
import { createApp, watch } from 'vue'
import router from './router'
import App from './App.vue'
import { createPinia } from 'pinia'
import dayjs, { loadDateLocale } from '@/utils/dayjs'
import { usersStore } from './stores/user'
import { initSocket } from './socket'
import { FrappeUI, setConfig, frappeRequest, toast } from 'frappe-ui'
import { telemetryPlugin } from '@framework/ui/telemetry/index'
import { registerDirectives } from './directives'
import { dedupeToasts } from '@/utils/toastDedupe'
import { dropUnsetGetParams, resourceErrorMessage } from '@/utils/resource'
import { keepFlowUsableBesideDialogs } from '@/utils/flowBesideDialogs'
import { uploadBigFilesInChunks } from '@/utils/chunkedUpload'
import { routeFlowLinks } from '@/utils/flowLinks'
import { followFlowChanges } from '@/utils/followFlow'
import { canEditPrograms } from '@/utils/recordRoutes'
import { FrappeVue, createFrappe, swrConfig } from '@/data'

let pinia = createPinia()
let app = createApp(App)
setConfig('resourceFetcher', (options) =>
	frappeRequest(dropUnsetGetParams(options))
)
dedupeToasts()
keepFlowUsableBesideDialogs()
setConfig('maxFileSize', window.max_file_size)
uploadBigFilesInChunks()

app.use(FrappeUI)
app.use(pinia)
app.use(router)
app.use(translationPlugin)
registerDirectives(app)
app.provide('$dayjs', dayjs)
const socket = initSocket()
app.provide('$socket', socket)
// A failed save with no onError of its own shows as a toast, as submitResource did.
const onError = (error) => toast.error(resourceErrorMessage(error))
app.use(FrappeVue, createFrappe({ socket, swrConfig, onError }))

const { userResource } = usersStore()
app.provide('$user', userResource)
const recordRouteContext = () => ({
	canEditPrograms: canEditPrograms(userResource.data),
})
routeFlowLinks(router, recordRouteContext)
followFlowChanges(router, socket, recordRouteContext)

watch(userResource, () => {
	if (userResource.data) {
		// The router lets the plugin record each page a new site's admins and
		// learners visit (only for sites under 15 days old).
		app.use(telemetryPlugin, { app_name: 'lms', router })
	}
})

app.config.globalProperties.$user = userResource

Promise.all([loadTranslations(), loadDateLocale()]).finally(() =>
	app.mount('#app')
)
