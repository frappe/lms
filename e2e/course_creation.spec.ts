import { test, expect } from "./fixtures";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
	addCategory,
	button,
	deleteLeftovers,
	waitForApiCall,
} from "./helpers";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// Unique per run: generate_slug() (lms/lms/utils.py) doesn't error on a
// title collision, it appends "-1", "-2"... which would silently desync
// every hardcoded courseSlug reference below against a leftover from a
// previous failed run. A fresh title sidesteps that outright — no leftover
// to collide with, and no beforeAll needed to hunt one down and delete it.
const courseTitle = `Test Course ${Date.now()}`;
// Set once the create step below redirects; every later test in this file
// reuses it, same as the course itself.
let courseSlug: string;
// The thumbnail is uploaded unattached, so deleting the course leaves it.
let thumbnailFile: string;
const description =
	"Test Course Description. I need a very big description to test the UI. This is a very big description. It contains more than once sentence. Its meant to be this long as this is a UI test. Its unbearably long and I'm not sure why I'm typing this much. I'm just going to keep typing until I feel like its long enough. I think its long enough now. I'm going to stop typing now.";

// Both a button and a [role=tab] can host the same label depending on
// screen size (CourseDetail's tab bar collapses to a dropdown on mobile).
const settingsTab = (page: import("@playwright/test").Page) =>
	page
		.getByRole("button")
		.or(page.getByRole("tab"))
		.filter({ hasText: "Settings" });

test.describe("Course Creation", () => {
	// Every test after the first reads the course the first one creates, and
	// courseSlug lives only in the worker that set it. Serial retries the whole
	// chain in one worker instead of rerunning a later test without it.
	test.describe.configure({ mode: "serial" });

	// "deletes the course" removes the course through the UI; this catches a
	// chain that failed before it, and the thumbnail no UI flow deletes.
	test.afterAll(async () => {
		await deleteLeftovers([
			{ method: "lms.lms.doctype.lms_course.lms_course.delete_course", args: { course: courseSlug } },
			{ doctype: "File", name: thumbnailFile },
		]);
	});

	test("creates a new course with settings", async ({ page }) => {
		await page.goto("/lms/courses");

		// The header's: an empty list offers its own New Course.
		await page
			.locator("header")
			.getByRole("button", { name: "New course" })
			.click();
		await page.waitForURL(/\/lms\/courses\/new$/);

		// A new course is its own page (NewCoursePage.vue): the course overview,
		// edited in place, saved once with Save.
		const main = page.getByRole("main");
		await main.getByRole("textbox", { name: "Course title" }).fill(courseTitle);
		// A new course first asks how to build it; writing it yourself opens the course page.
		await main.getByRole("button", { name: /Write it yourself/ }).click();
		await expect(main.getByRole("textbox", { name: "Course title" })).toHaveValue(courseTitle);
		await addCategory(page);

		// The page pre-fills the signed-in user as instructor; the course does
		// not save without one.
		await expect(main.getByRole("button", { name: "Frappe" })).toBeVisible();

		// Tags. A new tag is the `Create "<tag>"` option CourseTagsField adds once
		// the query reaches it, and reka only highlights that option a tick
		// later, so an Enter pressed straight after typing can select nothing.
		// Click the option itself, and redo the pick when the click lands on an
		// option the list was re-rendering: no badge for the tag shows then.
		const tagsTrigger = main.getByRole("button", { name: "Add tag" });
		const tagInput = page.locator(
			'[data-slot="content-body"] [data-slot="input"]'
		);
		for (const tag of ["Learning", "Frappe", "ERPNext"]) {
			await expect(async () => {
				if (!(await tagInput.isVisible())) await tagsTrigger.click();
				await tagInput.fill(tag);
				await page
					.getByRole("option", { name: `Create "${tag}"` })
					.click({ timeout: 5000 });
				await expect(
					main.getByRole("button", { name: `Remove tag ${tag}` })
				).toBeVisible({ timeout: 5000 });
			}).toPass({ timeout: 20000 });
		}
		await page.keyboard.press("Escape");

		await main
			.getByRole("textbox", { name: /^Short introduction/ })
			.fill("Test Course Short Introduction to test the UI");

		// Preview video: the dialog's field has a URL input beside a hidden file
		// input, so target the URL input by its accessible name.
		await main.getByRole("button", { name: "Add preview video" }).click();
		const videoDialog = page.getByRole("dialog", { name: "Preview video" });
		await videoDialog
			.getByRole("textbox", { name: "YouTube link" })
			.fill("https://www.youtube.com/embed/-LPmw2Znl2c");
		await videoDialog.getByRole("button", { name: "Done" }).click();

		// Last: the description's toolbar hides on blur, and when that shrinks a
		// page scrolled to its end, the card beside it moves between mousedown
		// and mouseup, so a click on its video button is lost.
		await main
			.getByRole("textbox", { name: "About this course" })
			.fill(description);

		await page
			.locator("header")
			.getByRole("button", { name: "Save", exact: true })
			.click();

		// Saving opens the course's own page. The slug isn't known ahead of time
		// (see the courseTitle comment above), so it's read off the URL Vue
		// Router actually lands on. Excluding "new" is what waits for the
		// redirect rather than the draft page's own already-current URL.
		await page.waitForURL(/\/lms\/courses\/(?!new(?:$|[/?#]))[^/?#]+(#.*)?$/, {
			timeout: 10000,
		});
		courseSlug = new URL(page.url()).pathname.split("/").pop() as string;

		// The thumbnail is set in Settings.
		await settingsTab(page).click();
		const upload = waitForApiCall(page, "/api/method/upload_file");
		const chooser = page.waitForEvent("filechooser");
		await page.getByTestId("upload-image").click();
		await (
			await chooser
		).setFiles(path.join(__dirname, "fixtures/profile.png"));
		thumbnailFile = (await (await upload).json()).message.name;

		await button(page, "Save").click();
		// Save writes the whole doc, published flag included, and reloads it
		// afterwards. Publishing while that is in flight lets the stale copy
		// land last, so wait for the save and start publish from a fresh page.
		await expect(page.getByText("Course updated successfully")).toBeVisible();
		await page.reload();

		// Publish. Not the toast: its wording reads `published` when the request
		// returns, and a reload already in flight can carry the new value, so a
		// successful publish can say "Course unpublished". The header's badge
		// and Publish button change only once a reload returns the course as
		// published.
		const header = page.locator("header");
		await header.getByRole("button", { name: /^Publish$/ }).click();
		await expect(header.getByText(/^Published$/)).toBeVisible({
			timeout: 20000,
		});
		await expect(header.getByRole("button", { name: /^Publish$/ })).toHaveCount(
			0
		);

		// Reload and verify published state
		await page.reload();
		await expect(header.getByText(/^Published$/)).toBeVisible({
			timeout: 10000,
		});
		await expect(header.getByRole("button", { name: /^Publish$/ })).toHaveCount(
			0
		);
	});

	test("adds a chapter and a lesson", async ({ page }) => {
		await page.goto(`/lms/courses/${courseSlug}`);
		// exact: the overview's "Course content" heading sits on the same page.
		await page
			.getByRole("button", { name: "Content", exact: true })
			.or(page.getByRole("tab", { name: "Content", exact: true }))
			.click();
		// A course without chapters shows one empty state in place of the
		// chapters panel and its toolbar; its "Create chapter" is the only way
		// in, and it waits on the course as well as the outline.
		const createChapter = page.getByRole("button", { name: "Create chapter" });
		await expect(createChapter).toBeVisible({ timeout: 20000 });

		// Scope to the chapter dialog by its Title field.
		await createChapter.click();
		const chapterDialog = page
			.locator("[data-dismissable-layer]")
			.filter({ has: page.locator("label", { hasText: "Title" }) });
		await expect(chapterDialog).toBeVisible();
		await chapterDialog
			.locator("label")
			.filter({ hasText: "Title" })
			.locator("xpath=..")
			.locator("input")
			.fill("Test Chapter");
		// ChapterForm.vue is a form route now, and a new chapter submits with
		// "Add".
		await chapterDialog.getByTestId("chapter-save").click();
		// exact: the editor's next empty state names the chapter in a sentence.
		await expect(page.getByText("Test Chapter", { exact: true })).toBeVisible({
			timeout: 15000,
		});

		// "Add Lesson" opens an empty draft with the title focused; nothing is
		// created until a title is typed. The lesson is created after 3 s of
		// idle typing (or on blur) and then shows in the outline.
		await button(page, "Add Lesson").click({ timeout: 10000 });
		const titleField = page.locator("textarea.lesson-title");
		await expect(page.getByTestId("outline-draft-lesson")).toBeVisible({
			timeout: 15000,
		});
		await expect(titleField).toHaveValue("");
		const createResponse = waitForApiCall(
			page,
			"/api/method/lms.lms.lessons.editing.create_lesson",
			15000
		);
		await titleField.fill("Test Lesson");
		await createResponse;
		await expect(
			page.getByTestId("outline-lesson").filter({ hasText: "Test Lesson" })
		).toBeVisible({ timeout: 15000 });

		// Regression: deleting the lesson open in the editor must drop back to
		// the empty "choose a lesson" state. Add a throwaway lesson, delete it
		// (the last row, just added), and assert the editor cleared and "Test
		// Lesson" survived.
		await button(page, "Add Lesson").click({ timeout: 10000 });
		await expect(titleField).toHaveValue("");
		const throwawayResponse = waitForApiCall(
			page,
			"/api/method/lms.lms.lessons.editing.create_lesson",
			15000
		);
		await titleField.fill("Throwaway lesson");
		await titleField.blur();
		await throwawayResponse;
		await expect(
			page.getByTestId("outline-lesson").filter({ hasText: "Throwaway lesson" })
		).toBeVisible({ timeout: 15000 });
		await page
			.getByTestId("outline-lesson")
			.last()
			.locator(".lucide-trash-2")
			.click({ force: true });
		await expect(page.getByText("Delete this lesson?")).toBeVisible();
		await page
			.locator("[data-dismissable-layer]")
			.getByRole("button", { name: "Delete" })
			.click();
		await expect(page.getByText("Lesson deleted successfully")).toBeVisible();
		await expect(page.getByText("Pick a lesson to edit")).toBeVisible();
		await expect(page.getByTestId("outline-lesson")).toHaveCount(1);
		await expect(
			page.getByTestId("outline-lesson").filter({ hasText: "Test Lesson" })
		).toBeVisible();
	});

	test("verifies the course overview", async ({ page }) => {
		await page.goto(`/lms/courses/${courseSlug}`);

		await expect(page).toHaveURL(new RegExp(`/lms/courses/${courseSlug}`), {
			timeout: 10000,
		});
		// The instructor's overview is the course's edit form, so the title and
		// introduction are field values.
		const main = page.getByRole("main");
		await expect(
			main.getByRole("textbox", { name: "Course title" })
		).toHaveValue(courseTitle);
		await expect(
			main.getByRole("textbox", { name: /^Short introduction/ })
		).toHaveValue("Test Course Short Introduction to test the UI");
		// Each saved tag is a badge with its own remove button.
		for (const tag of ["Learning", "Frappe", "ERPNext"]) {
			await expect(
				main.getByRole("button", { name: `Remove tag ${tag}` })
			).toBeVisible();
		}
		await expect(page.locator("iframe").first()).toHaveAttribute(
			"src",
			"https://www.youtube.com/embed/-LPmw2Znl2c"
		);
		// Chapter shows in the course content (the lesson was verified in the
		// editor outline in the previous test).
		await expect(page.getByText("Test Chapter")).toBeVisible({
			timeout: 15000,
		});
	});

	test("deletes the course", async ({ page }) => {
		await page.goto(`/lms/courses/${courseSlug}`);

		await settingsTab(page).click();

		await page
			.locator("header")
			.getByRole("button", { name: "Course options" })
			.click({ timeout: 10000 });
		await page.getByRole("menuitem", { name: "Delete" }).click();
		await page
			.getByRole("dialog", { name: "Delete course" })
			.getByRole("button", { name: "Delete" })
			.click();

		await expect(page).toHaveURL(/\/lms\/courses(\/|\?|$)/, { timeout: 10000 });
		await expect(page.getByText(courseTitle)).toHaveCount(0);
	});
});
