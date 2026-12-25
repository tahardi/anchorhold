# Orchard Architecture
Orchard is a desktop app that runs several coding agent sessions side by side.
## Session Manager
Each tab owns one agent process. The session manager restarts a crashed process and replays the last 200 lines of output.
## Inbox
When a session finishes or needs input it posts a message to the inbox. The home tab is not a normal session, so its events go through a separate channel.
## Storage
Tab state is stored in one JSON file per project under the app data folder. We rejected SQLite because users wanted to hand-edit the files.
