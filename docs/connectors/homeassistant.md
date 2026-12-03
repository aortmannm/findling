# Home Assistant connector

Indexes what your home is made of: entities with their names, areas, device
classes and units; automations with their descriptions; scripts; scenes; and
to-do lists with their items. Entity states and history are not indexed, so the
index only changes when the configuration does.

| Kind | Deep link |
|---|---|
| automation | `/config/automation/edit/<id>` |
| script | `/config/script/edit/<object_id>` |
| scene | `/config/scene/edit/<id>` |
| todo | `/todo?entity_id=<entity>` |
| entity | `/config/devices/device/<device>?more-info-entity-id=<entity>`, or `/config/entities?more-info-entity-id=<entity>` without a device (needs an HA admin to open) |

## Setup

1. Create a user `findling` (non-admin is fine) and a long-lived access token for
   it (Profile → Security).
2. Add to `findling.toml`:

   ```toml
   [connectors.homeassistant]
   url = "http://homeassistant.example:8123"
   token = "${HA_TOKEN}"
   # exclude_domains = ["update", "event", "button", "image", "camera", "device_tracker"]
   # include_todo_items = true
   # poll_interval = 300
   ```

## What it calls

`GET /api/states`, `GET /api/config/automation/config/<id>`, and two read-only
`POST`s: `/api/template` (to read area names) and
`/api/services/todo/get_items?return_response` (returns items, changes nothing).
