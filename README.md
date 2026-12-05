<p align="center">
  <!-- Plain <img> with an absolute URL: the HACS/Marketplace README renderer
       doesn't support <picture>/<source>, and relative paths only resolve on
       GitHub. -->
  <img alt="Brightwheel" src="https://raw.githubusercontent.com/jaswinne/brightwheel-home-assistant/master/custom_components/brightwheel/brand/logo%402x.png" width="420">
</p>

# Brightwheel for Home Assistant

A Home Assistant custom integration for [Brightwheel](https://mybrightwheel.com/), the daycare and preschool app that shares check-ins, potty/meal/nap logs, photos, chat messages, forms, and sign-up sheets with parents.

> Unofficial. Not affiliated with or endorsed by Brightwheel. It uses the same web API as the Brightwheel website, which is undocumented and may change or break at any time.

> **Fork note:** This fork (`jaswinne/brightwheel-home-assistant`, currently `v1.8.1`) extends [sNNNeaker/brightwheel-home-assistant](https://github.com/sNNNeaker/brightwheel-home-assistant) with first-class **potty tracking**, **chat messages**, **school forms/calendars**, **sign-up sheets**, **browser-cookie auth fallback + rotated cookie persistence**, and **school-hours polling**.

---

## Entities

### Per child (one device per student)

| Entity | Description |
|--------|-------------|
| `binary_sensor` **Checked in** | `on` if the newest check-in/out event today is a check-in; attributes: `school`, `school_id`, `enrollment_status` |
| `sensor` **Last check-in** / **Last check-out** | Timestamp; attribute: `by` |
| `sensor` **Last potty** | Timestamp of newest potty log; attributes: `today_count`, `details`, `note`, `by`, `today` |
| `sensor` **Latest activity** | Friendly type of the newest activity; attributes: `time`, `details`, `note`, `by`, `today` |
| `sensor` **Latest message** | Most recent school chat message; attributes: `by`, `body`, `time`, `attachments` |
| `sensor` **Forms due** | Count of due/open forms, documents, and calendars; attributes: `due_date`, `forms` |
| `image` **Latest photo** | Newest photo from the last 14 days; attribute: `photo_url` (auto-clears cache when URL changes) |
| `image` **Profile photo** | Child's Brightwheel profile photo, or another linked `image` entity (see [Photo source](#photo-source)) |
| `event` **Activity** | Fires for every unseen activity, message, or form: `check_in`, `check_out`, `potty`, `food`, `nap`, `photo`, `video`, `note`, `incident`, `message`, `form`, `other` (attributes include `student_name`, `time`, `details`, `note`, `by`, `photo_url`) |

### Account-level (`Brightwheel Account` device)

| Entity | Description |
|--------|-------------|
| `sensor` **Open sign-ups** | Count of upcoming sign-up sheets with open spots; attributes: `open_upcoming`, `all_upcoming`, `total_sheets` |
| `event` **Sign-up sheets** | Fires `new_signup` whenever the school publishes a new sign-up sheet; attributes: `sheet_id`, `name`, `description`, `slot_dates`, `available_spots`, `signed_up`, `by` |

Each child is a device whose model shows the school name and enrollment status (when not `Active`). Students without activity read permission (e.g., Approved Pickup-only profiles) are skipped gracefully.

---

## Installation

> **Important:** To get this fork's potty, chat message, forms, and sign-up sheet features, install it as a **Custom Repository** pointing to `https://github.com/jaswinne/brightwheel-home-assistant` (searching the default HACS catalog by name installs the upstream repo instead).

### Via HACS or Home Assistant Marketplace (Recommended)

Click this 1-click button to add the repository directly:

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=jaswinne&repository=brightwheel-home-assistant&category=integration)

Or add manually:
1. Open **HACS** (or **Settings → Marketplace** on HA 2026.11+) → **Custom repositories** (or **Add from link**).
2. Paste `https://github.com/jaswinne/brightwheel-home-assistant` and select type **Integration**.
3. Download **Brightwheel** and **restart Home Assistant**.

### Manual

Copy `custom_components/brightwheel/` into your Home Assistant `config/custom_components/brightwheel/` directory and restart Home Assistant.

---

## Setup & Re-authentication

1. Go to **Settings → Devices & services → + Add integration → Brightwheel** (or click below):

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=brightwheel)

2. Choose **Email & Password** (Brightwheel emails a 2FA verification code) — **or** use the **Browser Cookie** fallback (`_brightwheel_v2` from `schools.mybrightwheel.com`) if needed.
3. Your password is never stored — only the session credentials returned by Brightwheel (and rotated cookies are persisted automatically).

If the session eventually expires, Home Assistant creates a **Re-authenticate** prompt in **Settings → Devices & services**.

---

## Options

### Students
**Settings → Devices & services → Brightwheel → Configure → Students** lets you choose which children on the account are tracked (useful for hiding graduated or duplicate school enrollments). Unchecked children are not polled and their devices are removed.

### Photo source
**Settings → Devices & services → Brightwheel → Configure → Photo sources** lets each child's **Profile photo** mirror any other `image` entity in Home Assistant instead of Brightwheel's own avatar.

---

## Automation Examples

### 1. School Message Push Notification (with Brightwheel Timestamp)

Prepends the exact time the teacher sent the message in Brightwheel (`attributes.time`), rather than when Home Assistant polled it:

```yaml
- id: brightwheel_new_message_alert
  alias: "Brightwheel: New School Message"
  mode: queued
  triggers:
    - trigger: state
      entity_id:
        - event.child_name_activity
  conditions:
    - condition: template
      value_template: >-
        {{ trigger.to_state is not none
           and trigger.to_state.state not in ('unknown', 'unavailable')
           and (trigger.from_state is none or trigger.from_state.state != 'unavailable')
           and trigger.to_state.attributes.get('event_type') == 'message' }}
  actions:
    - action: notify.mobile_app_your_iphone
      data:
        title: "Brightwheel Message — {{ trigger.to_state.attributes.get('student_name', 'School') }}"
        message: >-
          {% set raw_t = trigger.to_state.attributes.get('time') %}
          {% set t = as_local(as_datetime(raw_t)).strftime('%-I:%M %p') if raw_t else '' %}
          {% if t %}{{ t }} · {% endif %}{{ trigger.to_state.attributes.get('by') or 'School' }}:
          {{ trigger.to_state.attributes.get('body') or '(attachment)' }}
        data:
          group: brightwheel-messages
```

### 2. Potty Log Notification (with Daily Count & Brightwheel Timestamp)

```yaml
- id: brightwheel_potty_alert
  alias: "Brightwheel: Potty Update"
  mode: queued
  triggers:
    - trigger: state
      entity_id:
        - event.child_name_activity
  conditions:
    - condition: template
      value_template: >-
        {{ trigger.to_state is not none
           and trigger.to_state.state not in ('unknown', 'unavailable')
           and (trigger.from_state is none or trigger.from_state.state != 'unavailable')
           and trigger.to_state.attributes.get('event_type') == 'potty' }}
  actions:
    - action: notify.mobile_app_your_iphone
      data:
        title: "Potty (#{{ state_attr('sensor.child_name_last_potty', 'today_count') or '?' }} today)"
        message: >-
          {% set raw_t = trigger.to_state.attributes.get('time') %}
          {% set t = as_local(as_datetime(raw_t)).strftime('%-I:%M %p') if raw_t else '' %}
          {% set d = trigger.to_state.attributes.get('details') %}
          {% set n = trigger.to_state.attributes.get('note') %}
          {% set by = trigger.to_state.attributes.get('by') %}
          {% if t %}{{ t }} · {% endif %}{{ d or 'Potty logged' }}{% if n %} — {{ n }}{% endif %}{% if by %} ({{ by }}){% endif %}
        data:
          group: brightwheel-potty
```

### 3. New Sign-Up Sheet Alert

```yaml
- id: brightwheel_new_signup_sheet_alert
  alias: "Brightwheel: New Sign-Up Sheet"
  mode: queued
  triggers:
    - trigger: state
      entity_id:
        - event.brightwheel_account_sign_up_sheets
  conditions:
    - condition: template
      value_template: >-
        {{ trigger.to_state is not none
           and trigger.to_state.state not in ('unknown', 'unavailable')
           and (trigger.from_state is none or trigger.from_state.state != 'unavailable')
           and trigger.to_state.attributes.get('event_type') == 'new_signup' }}
  actions:
    - action: notify.mobile_app_your_iphone
      data:
        title: "Brightwheel Sign-Up: {{ trigger.to_state.attributes.get('name') or 'New sheet' }}"
        message: >-
          {{ trigger.to_state.attributes.get('description') or 'New sign-up sheet posted' }}
          {% set spots = trigger.to_state.attributes.get('available_spots') %}
          {% if spots is not none %} ({{ spots }} spots open){% endif %}
        data:
          group: brightwheel-signups
```

---

## Credits and License

Forked from [sNNNeaker/brightwheel-home-assistant](https://github.com/sNNNeaker/brightwheel-home-assistant), originally based on [pmartindev/brightwheel-home-assistant](https://github.com/pmartindev/brightwheel-home-assistant). Licensed under Apache-2.0 — see [LICENSE](LICENSE).
