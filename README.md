# Crash Team Racing Expanded – Chaos Voting Client

Let your Twitch chat choose the next Chaos effect in the game.
Viewers vote by typing a number. OBS can show the live results.

## Run on Windows

Download `CTREChaosVoting.exe` from [Releases](https://github.com/thecodingbob/ctr-chaos-voting-client/releases)
and double-click it on Windows x64. Python is included.

<details>
<summary>Run from source instead</summary>

Install Python 3.15 with Tkinter. In PowerShell, run these commands once
from the project folder.

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Launch the client from the same folder.

```powershell
.\.venv\Scripts\python.exe -m chaos_voting.ui
```

</details>

## Try a practice round

Try sample effects and the overlay without Twitch, CTR or changes to game files.

1. Open **Simulation**. Keep the defaults, set **Simulated viewers** to `0` for
   an empty round, or use an even number above zero for **Tie between 1 and 2**.
2. Click **Start preview**. During a vote, **Simulate disconnect** lets you test reconnection.
3. Click **Stop** before changing settings or switching to Twitch.

## Connect to CTR Expanded

In CTR Expanded, enable Chaos for your game mode and set the trigger to **External**.
Run the client on the same PC as the game. Use one client per `chaos` folder.

Select **Twitch** or, for a test without Twitch, select **Simulation** and
enable **Use real CTR files and send winning commands**. Both modes send
commands to the game **even if nobody votes**.

Under **Chaos files folder**, select the folder containing `effects`. Set
**Voting duration (seconds)** independently of the in-game effect interval.
For simulation, click **Start**. For Twitch, continue below.

### Start a Twitch session

1. Enter the **Client ID** of your public Twitch application or one supplied by the project maintainer.
2. Click **Connect Twitch**, open the displayed address and enter the code. Check the account name.
3. Under **Who can vote?**, keep **Everyone** or restrict votes to subscribers, VIPs, or either group.
4. Click **Start** to post choices and results in that account’s chat.

Restrictions apply to votes only. The client checks each message for a matching
badge, including messages from the streamer and moderators. Founders count as subscribers.

### How to vote

> 1: moon gravity | 2: infinite turbo | 3: giant karts

Send just `2` for infinite turbo. Each account’s last valid vote before the deadline counts.

Ties are settled randomly among the leaders. With no votes, all options have
an equal chance. Chat shows the winning vote count and explains any draw.

**Stop** leaves pending commands in place for CTR to process. If you stop
during the result announcement, chat may see a winner even when the client
skips the command.

## Show voting in OBS (optional)

1. Enable **OBS overlay** and click **Copy URL**.
2. In OBS on the same PC, add a [Browser source](https://obsproject.com/kb/browser-source).
   Leave **Local file** unchecked and paste the address into **URL**.
3. Start with **600 × 480** pixels. Increase the height for long effect names.

Uncheck **OBS overlay** to hide it.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| Waiting for the game to consume the command | Check that Chaos is enabled for your current game mode and the trigger is set to **External**. Voting resumes when CTR reads the pending command. The game may still reject the effect. |
| Missing or insufficient effects | Check the folder and make sure at least two distinct effects are available. The client retries automatically. |
| Twitch disconnects during a vote | The client cancels the incomplete round and tries to reconnect. If the session stops, check **Application logs** for the reason. |
| Authorization lost or access denied | Check the account and permissions, then click **Connect Twitch** and **Start** again. |
| Rate limit reached | Wait for the displayed delay. If the session stopped, click **Start** afterward. |
| Blank overlay | Check that the overlay is enabled, refresh the Browser source and make sure another client isn’t using port 8765. |

## Saved settings

The **Client ID** is masked on screen and saved in plain text. Twitch tokens
and authorization codes stay in memory. To reset preferences, close the client
and delete `%LOCALAPPDATA%\CTRE Chaos Voting\preferences.json`.

The overlay reopens if you left it enabled. Voting always starts manually,
and simulation reopens in preview mode.

<details>
<summary>Development and testing</summary>

After setting up the virtual environment, run the following in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest
```

The automated tests run without Twitch, CTR or OBS. Full live verification
with all three is still pending. See the [Chaos external provider specification](https://github.com/thecodingbob/ctr-native/blob/master/docs/features/CHAOS_EXTERNAL_PROVIDER.md)
for the game file protocol.

### Build the Windows executable

With Python 3.15 x64 and Tkinter installed, run `.\scripts\build.ps1` from
PowerShell. It creates a separate environment under `build`, runs the checks
and writes `dist\CTREChaosVoting.exe` and its SHA-256 checksum.
The build uses `__version__` in `chaos_voting/__init__.py` for both Windows versions.

Use `.\scripts\build.ps1 -OneDir` for troubleshooting. Keep the entire
`dist\CTREChaosVoting` folder together in this mode.

### Publish a release

In **Settings → Actions → General → Workflow permissions**, enable
**Allow GitHub Actions to create and approve pull requests** once.

1. Open **Actions → Prepare release → Run workflow** on `main`.
2. Choose **patch**, **minor** or **major** and run the workflow.
3. Review the PR from `release/vMAJOR.MINOR.PATCH`, approve the CI run if
   prompted, then merge it.

If PR creation fails after the branch is pushed, rerun **Prepare release**
with the same increment. It reuses the branch only if the base commit and
version change still match.

GitHub Actions builds the merged commit, checks the version and checksum,
then tags it and publishes the executable, checksum and generated release notes.
To release the current version without incrementing it, push a matching
`vMAJOR.MINOR.PATCH` tag on a commit in the history of `main`.

If an upload fails, rerun the failed job. It replaces both files in the
automated draft and verifies the tag before publishing. Published releases
and manual drafts are left alone.

</details>
