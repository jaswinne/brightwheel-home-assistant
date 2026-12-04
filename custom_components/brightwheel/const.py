"""Constants for the Brightwheel integration.

Modified 2026 by sNNNeaker: email/2FA login, new entities.
Enhanced fork: cookie persistence, cookie auth fallback, school-hours polling, logging.
"""

from datetime import timedelta

DOMAIN = "brightwheel"

CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_CODE = "code"
CONF_TOKEN = "token"
CONF_COOKIE = "cookie"
CONF_CSRF = "csrf"
CONF_GUARDIAN_ID = "guardian_id"
CONF_EXCLUDED_STUDENTS = "excluded_students"
CONF_STUDENTS = "students"

CONF_SCHOOL_HOURS_ONLY = "school_hours_only"
CONF_ACTIVE_INTERVAL = "active_interval"
CONF_OFF_HOURS_INTERVAL = "off_hours_interval"

DEFAULT_SCHOOL_HOURS_ONLY = True
DEFAULT_ACTIVE_INTERVAL = 15  # minutes (Mon-Fri 7:00-18:00)
DEFAULT_OFF_HOURS_INTERVAL = 120  # minutes (nights & weekends)
SCHOOL_START_HOUR = 7
SCHOOL_END_HOUR = 18

SCAN_INTERVAL = timedelta(minutes=DEFAULT_ACTIVE_INTERVAL)
HISTORY_DAYS = 14
MAX_TODAY_ACTIVITIES = 30
