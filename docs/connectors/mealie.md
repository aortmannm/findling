# Mealie connector

Indexes every recipe: name, description, ingredients, steps, notes, tags and
categories. A hit opens the recipe in Mealie (`/g/<group>/r/<slug>`).

## Setup

1. In Mealie, log in as a dedicated user and create a token (Profile → API Tokens).
2. Add to `findling.toml`:

   ```toml
   [connectors.mealie]
   url = "http://mealie.example:9925"
   token = "${MEALIE_TOKEN}"
   # group_slug = "home"        # default: the token user's group
   ```

## Live updates

Every `poll_interval` seconds Findling reads the recipe list and fetches only the
recipes whose update time changed. Deleted recipes disappear on the next sync.
