// Copyright (c) 2022, Frappe and contributors
// For license information, please see license.txt

frappe.ui.form.on("LMS Certificate Request", {
	refresh: function (frm) {
		if (!frm.doc.google_meet_link && frm.doc.status == "Upcoming") {
			frm.add_custom_button(__("Generate Google Meet Link"), () => {
				frappe.call({
					method: "lms.lms.evaluations.requests.schedule_meeting",
					args: { request: frm.doc.name },
					callback: () => frm.reload_doc(),
				});
			});
		}
	},

	onload: function (frm) {
		frm.set_query("member", function (doc) {
			return {
				filters: {
					ignore_user_type: 1,
				},
			};
		});
	},
});
