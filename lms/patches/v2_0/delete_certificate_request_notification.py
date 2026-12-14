import frappe


def execute() -> None:
	delete_notification("Certificate Request Creation")
	delete_notification("Certificate Request Reminder")


def delete_notification(notification_name: str) -> None:
	if frappe.db.exists("Notification", notification_name):
		frappe.db.delete("Notification", notification_name)
