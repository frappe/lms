# Frappe Learning — Project Context

## What this project is

Frappe Learning (`frappe/lms`) is a learning management system built on the Frappe
Framework. The backend is a Frappe app in `lms/`; the learner and instructor UI is a
Vue 3 single-page app in `frontend/`, built with frappe-ui and served at `/lms`.

Instructors build courses (chapters and lessons with quizzes, assignments and
programming exercises) and run batches (a group of students taking courses together
with live classes, assessments and evaluations). Learners enroll, track progress and
earn certificates.

---

## Layout

| Path | What lives there |
|---|---|
| `lms/lms/doctype/` | The DocTypes and their controllers |
| `lms/lms/<topic>/` | Whitelisted methods and logic by topic, e.g. `lessons/`, `payments/`, `users/`; what is about one DocType lives in its controller |
| `lms/lms/access/` | Shared access rules: who may read, change or enroll in courses, batches, lessons and assessments. Each DocType's `has_permission` / `get_permission_query_conditions` hooks live in its controller |
| `lms/hooks.py` | App hooks: permissions, scheduler jobs, website routes |
| `lms/patches.txt`, `lms/patches/` | Data patches for existing sites |
| `lms/www/` | Web entry points; `_lms.html` is the built SPA shell |
| `frontend/src/routes.js` | Every frontend route |
| `frontend/src/pages/` | One component per route |
| `frontend/src/components/` | Shared components |
| `frontend/src/composables/` | Shared logic, e.g. `useFormRoute` for forms opened as child routes |
| `frontend/src/stores/` | Session, user and settings stores |
| `frontend/src/tests/` | Vitest tests |
| `lms/tests/` | Python tests |
| `e2e/` | Playwright UI tests |
| `skills/frappe-learning/` | A skill that explains the product to AI assistants |

`lms/public/frontend/` and `lms/www/_lms.html` are build output and are not committed.

---

## Conventions

- Access checks go through the helpers in `lms/lms/access/`, not role checks
  written inline. A method with `allow_guest=True` needs a rate limit and must not
  return content a guest cannot open.
- Learners are Website Users; every other LMS role opens Desk. A whitelisted method that
  a learner's page calls needs `@allow_learners` above `@frappe.whitelist` and a line in
  `lms/tests/learner_endpoints.txt`. Without it Frappe v17 refuses learners the method; v16
  does not, so the method still checks who may call it.
- Code runs on Frappe v16 and v17. What v16 lacks goes in `lms/lms/compat.py`.
- Business logic and validation belong in the DocType controller, not only in a
  whitelisted method or the Vue form.
- Schema changes that affect existing sites need a patch in `lms/patches.txt`.
- UI uses frappe-ui components before custom markup.
- Text a user reads is wrapped in `__()` in Vue and `_()` in Python so it can be
  translated. Translations are managed on Crowdin; do not edit `lms/locale/` by hand.
- When fixing a bug, check its siblings: course and batch; quiz, assignment and
  programming exercise; lesson page and course editor; desktop and mobile layout.

---

## Hooks for other apps

### `lms_scorm_data_handlers`: keep your own SCORM data

A SCORM package runs in a sandbox with no session, so its scripts cannot call the API.
The LMS stores only the CMI values it needs for completion, resuming and time spent.
Every other `cmi.*` value the package sets goes to these hooks, so a site can store it.

```python
# your_app/hooks.py
lms_scorm_data_handlers = ["your_app.scorm.save_learner_data"]

# your_app/scorm.py
def save_learner_data(*, enrollment, lesson, member, values):
	...
```

- **When it runs:** on each progress report from the player, after the server has
  checked that the session user is enrolled and the lesson is open to them, and after
  the progress row is written. The player sends a report about once a second while the
  package changes values, and at once when its status changes.
- **What it receives (keyword arguments):**
  - `enrollment`: the learner's `LMS Enrollment` document.
  - `lesson`: the `Course Lesson` name.
  - `member`: the learner's user ID.
  - `values`: a dict of the `cmi.*` keys in this report that the LMS does not track,
    mapped to strings. Tracked keys, session times and `cmi.suspend_data` are not in it.
- **Limits:** keys must start with `cmi.` and be at most 255 characters. Each value is
  cut to 1024 characters. At most 100 keys per report; the rest are dropped and logged
  to the `lms.scorm` logger.
- **Errors:** the hook runs in the report's transaction. If it raises, the whole report
  fails and the learner's progress from that report is not saved.
- **Doc events:** only the report that completes the lesson saves `LMS Course Progress`
  through the document lifecycle, so its doc events and webhooks fire. The other
  reports write the row directly, because the doctype tracks changes and a save each
  second would write a Version every time. Use this hook for data from every report.

---

## Tests

```bash
# Python, from the bench directory
bench --site <site> run-tests --app lms

# Frontend, from frontend/
yarn test             # single run
yarn test:watch       # watch mode

# UI tests, from the app root
yarn test-local       # Playwright with its UI
```

- New features need a test that fails without the change.
- Python tests must create the users they act as. The helpers in
  `lms/tests/test_helpers.py` default to `frappe@example.com`, which does not exist in CI.
- Pull requests into `develop` and the hotfix branches skip the server, UI and frontend suites.
  They run every hour on `develop`, `version-16-hotfix` and `version-16`, started by Branch Tests
  (`branch-status.yml`), which lives on `develop` alone because GitHub runs scheduled
  workflows only from the default branch. The pull request shows the result as Develop
  status or Version-16-hotfix status, and the README's badges show each branch, read from the
  `branch-test-badges` branch that Branch Tests writes. Label a pull request
  `Run Server Tests`, `Run UI Tests` or `Run Frontend Tests` to run a suite on it. A pull request that fixes a
  failing branch is labelled `fixes-develop`: it runs the full suites, and its status
  turns green once the failing ones pass on it.

---

## Commits and pull requests

- Conventional Commits: `feat:`, `fix:`, `refactor:`, `test:`, `docs:`, `ci:`, with
  an optional scope such as `fix(quiz):`.
- One commit per coherent change.
- Pull requests go to `develop`. Fixes reach a release line through its hotfix
  branch, with the `backport version-16-hotfix` label. `version-16` is released every
  week; `version-15` gets a fix (`backport version-15-hotfix`) only when a customer
  needs one.
- A UI change needs before and after screenshots in the PR.
- Pre-commit runs ruff, prettier and eslint. If a hook changes a file, stage it again
  and recommit.
