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
The OBS server and browser page live together in `chaos_voting/overlay/`.
Tests mirror this layout under `tests/`.

The project currently contains a platform-independent voting round, a game
file adapter, and explicitly driven session orchestration with tests. The
session requires a platform adapter to forward connection changes and votes,
and a caller to schedule ticks. The Twitch adapter can send announcements via
the Helix API. A public-client device authorization flow keeps tokens in memory.
The authorization worker validates the grant at sign-in and hourly while
connected, even between voting sessions. It renews the token five minutes
before expiry (halfway through the remaining lifetime for short grants).
Chat requests and new EventSub subscriptions use the latest validated token.
An explicitly driven
EventSub receiver can subscribe and forward chat events. A blocking runner
connects it to the session, drains notifications before ticks, and retries
connections after temporary failures. EventSub authorization and permission
errors stop the session. For HTTP 429 the client waits until the rate limit
resets before reconnecting, using 60 seconds when no usable delay is provided.
Stop interrupts the wait. Failed chat announcements stop the session without
resending the message. Check the displayed reason and wait before restarting
if Twitch reports a rate limit.
At Twitch's keepalive deadline the receiver checks for queued messages and
allows up to two extra seconds for delivery. During that check the runner
holds off on closing the round. The voting deadline stays unchanged. Continued
silence cancels an open round and triggers reconnection.
The desktop app runs the session on a worker thread and reads immutable snapshots.
The session filters EventSub notification timestamps before round opening and
deduplicates accepted vote IDs across two rounds. Ordinary chat messages and
out-of-range choices do not use the 10,000-ID budget per round.
Twitch's notification timestamp is not necessarily the chat publication time.
Votes processed after the monotonic deadline are ignored, and processing order
may not match chat publication order. The optional OBS browser source reads
the same snapshots as the desktop. Live validation with Twitch, the game
and OBS is still pending.

## Try a simulation without Twitch

1. Run `.\.venv\Scripts\python.exe -m chaos_voting.ui` and select **Simulation**.
2. Set the voting duration and choose 0–1000 viewers (default 50). Each viewer
   votes once at random. Use 0 for an empty round or select **Tie between 1 and 2**
   with a positive even count. Allow at least a second for a visible vote.
3. Click **Start preview**. Sample effects and commands stay in memory. Results
   remain visible for three seconds before the next vote. The optional OBS
   overlay works as usual. No Twitch account or game folder is required.
4. During a vote, **Simulate disconnect** cancels the round. After five seconds
   the simulated chat reconnects and a fresh round can start.

To try the simulation with CTR, stop the preview, enable **Use real CTR files
and send winning commands**, select the Chaos folder and click **Start**.
This reads the real catalog and writes real commands, including for rounds
without votes. Use an External save and only one client per folder. Stopping
leaves any pending command in place. Simulation never posts to Twitch.

## Twitch session

1. Load an Adventure Chaos save with the **External** trigger. The game interval
   is independent of the voting duration. Use only one client per Chaos folder.
2. Run `.\.venv\Scripts\python.exe -m chaos_voting.ui` with Tkinter available.
   Select the folder containing `effects` and set the voting duration in seconds.
3. Enter the Client ID of your own public Twitch application or one supplied
   by the project maintainer. The field masks the ID on screen. Click **Connect
   Twitch** and follow the device authorization instructions. Check the displayed
   account before starting. The Client ID is saved locally in plain text.
4. Choose **Who can vote?** in the Twitch tab before starting. **Everyone**
   is the default. **Subscribers only** accepts subscriber and founder badges,
   **VIPs only** accepts the VIP badge, and **Subscribers or VIPs** accepts
   either group. Restricted rounds announce the requirement in chat. The
   client silently ignores messages without a matching channel badge, even
   from moderators or the broadcaster. This leaves Twitch chat open and
   requires no extra permissions. Simulation is unaffected.
5. Click **Start** to post voting options in that account's channel. Viewers
   send a single number from the announced choices. Their last valid vote
   counts. Chat displays effect names with spaces instead of hyphens. The
   closing message shows the winner's votes out of all valid votes and explains
   any random selection due to a tie or no votes.
   The window shows live counts, remaining time, the last winner,
   waiting states, errors and recent logs.
6. Click **Stop** before changing settings. Stop and window close wait for
   in-flight operations to finish. Stopping during the opening announcement
   prevents voting from opening. If the result announcement is already in
   flight, chat may still see the winner, but the client skips the game command
   when it sees Stop before submission. If Twitch rejects the current token, revokes
   access, or renewal fails, voting stops. Use **Connect Twitch** again and
   restart the session. Temporary validation failures retry in the background
   while the current token is valid. An uncertain refresh exchange is never
   repeated with the same refresh token.

An existing `command` blocks new rounds, including after a restart. The client
checks on the next tick after submission, then at most four times per second
while the command remains pending. Missing, invalid or insufficient catalogs
are retried once per second. The client logs the reason when it changes.
These waits do not delay chat reception or Stop. Stopping
leaves submitted commands in place for possible later consumption. When the
file disappears, the game has consumed the command. Activation is unconfirmed.
The presence of `effects` alone does not establish that the game is running.

## Local preferences

On normal exit, the desktop app saves preferences to
`%LOCALAPPDATA%\CTR Chaos Voting\preferences.json`. It restores the Chaos
folder, voting duration, Twitch Client ID, voting audience, selected tab,
simulated viewer count, tie setting and OBS overlay switch. An enabled
overlay starts its local server when you reopen the app.

The Client ID is masked on screen and stored in plain text. Twitch tokens
and authorization codes stay in memory. Voting always requires **Start**.
Simulation starts in preview mode even if you previously used real game files.
To reset preferences, close the app and delete the preferences file.

## Optional OBS overlay

1. Enable **OBS overlay** in the desktop app and click **Copy URL**.
   You can do this before authorization or during a session.
2. On the same PC, add a [Browser source](https://obsproject.com/kb/browser-source)
   in OBS. Leave **Local file** off and paste `http://127.0.0.1:8765/` into **URL**.
3. Start with a width of 600 and height of 480 pixels. Position the transparent
   source in your scene. The panel fills the source width and adjusts text
   and spacing to fit the available height. A taller source keeps long effect
   names more readable.

The panel shows the valid chat numbers, vote counts and shares, remaining
seconds, last winner and session messages. Stopping a session leaves its status
visible. Uncheck **OBS overlay** to stop the server and hide the panel.
The page connects to a read-only WebSocket on the same port. Each connection
receives the current state, then updates when the display changes, including
each countdown second. The page reconnects automatically after interruptions.
If OBS never loaded the page or still has the old polling version, refresh
the browser source once with the overlay enabled.

The overlay is off on first launch. It binds only to IPv4 loopback and serves a
read-only page and voting data accessible to local programs. It has no login,
control endpoints or external assets. If port 8765 is busy, the overlay stays
off and voting continues independently.

The game protocol is documented in
[Chaos external file provider](https://github.com/thecodingbob/ctr-native/blob/master/docs/features/CHAOS_EXTERNAL_PROVIDER.md).
