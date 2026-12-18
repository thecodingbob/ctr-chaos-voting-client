# CTR Native Expanded Chaos Voting Client

Desktop client for choosing Chaos effects through Twitch chat.
The project is in its initial development phase.

## Development environment

Python 3.15 is required. In PowerShell, from the project directory:

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Run checks and tests with:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest
```

Development dependencies use version ranges, not a lockfile: separate
installations may use different compatible versions.

## Current scope

The voting and session modules live in `chaos_voting/`; game and Twitch
integrations live in `chaos_voting/game/` and `chaos_voting/twitch/`.
Tests mirror this layout under `tests/`.

The project currently contains a platform-independent voting round, a game
file adapter, and explicitly driven session orchestration with tests. The
session requires a platform adapter to forward connection changes and votes,
and a caller to schedule ticks. The Twitch adapter can send announcements via
the Helix API. A public-client device authorization flow obtains and validates
tokens in memory and supports explicit token refresh; token storage, automatic
refresh and periodic validation are not yet implemented. An explicitly driven
EventSub receiver can subscribe and forward chat events. A blocking runner
connects it to the session, drains notifications before ticks, and retries
connections until asked to stop.
The desktop app runs the session on a worker thread and reads immutable snapshots.
The session filters EventSub notification timestamps before round opening and
deduplicates IDs across two rounds.
Twitch's notification timestamp is not necessarily the chat publication time.
Votes processed after the monotonic deadline are ignored, and processing order
may not match chat publication order. The optional OBS overlay is not yet
implemented. Live validation with Twitch and the game is still pending.

## Desktop interface

1. Load an Adventure Chaos save with the **External** trigger. The game interval
   is independent of the voting duration. Use only one client per Chaos folder.
2. Run `.\.venv\Scripts\python.exe -m chaos_voting.ui` with Tkinter available.
   Select the folder containing `effects` and set the voting duration in seconds.
3. Enter a registered public Twitch application's Client ID, click **Connect
   Twitch** and follow the device authorization instructions. Check the displayed
   account before starting. Settings and credentials are kept only in memory.
4. Click **Start** to post voting options in that account's channel. Viewers
   send a single number from the announced choices. Their last valid vote
   counts. The window shows live counts, remaining time, the last winner,
   waiting states, errors and recent logs.
5. Click **Stop** before changing settings. Stop and window close wait for
   in-flight operations to finish. Reauthorize after token expiry.

An existing `command` blocks new rounds, including after a restart. Stopping
leaves submitted commands in place for possible later consumption. When the
file disappears, the game has consumed the command. Activation is unconfirmed.
The presence of `effects` alone does not establish that the game is running.

The game protocol is documented in
[Chaos external file provider](https://github.com/thecodingbob/ctr-native/blob/master/docs/features/CHAOS_EXTERNAL_PROVIDER.md).
