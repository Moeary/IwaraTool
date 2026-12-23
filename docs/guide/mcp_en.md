# Letting an AI agent manage IwaraTool (MCP)

[中文](./mcp.md) | [日本語](./mcp_ja.md) | [Back to README](../../README.md)

IwaraTool has an [MCP](https://modelcontextprotocol.io) server, so Claude Code and other AI agents can sign in, refresh subscriptions, download, follow progress and repair files. It is **off by default**, and available in the desktop app and the NAS server; the Android app and the WebAssembly page do not have it.

## Turning it on

1. Open Settings → System → AI agents and turn on "Let AI agents manage the app (MCP)".
2. Click "Copy Claude Code command" and run it in a terminal. For other clients use "Copy JSON config".

| | Address | Who can connect |
| --- | --- | --- |
| Desktop app | `http://127.0.0.1:8571/mcp` (the port can be changed) | Programs on this computer only, while the app runs |
| NAS server | The web address plus `/mcp`, such as `http://nas:8550/mcp` | Programs that reach the address and have the token |

What you copy contains a token. Whoever has it can manage the app, so treat it like a password. It is separate from the web access password, is kept in `mcp.json` in the data folder and never goes into a backup. "New token" makes the old one invalid at once. Use HTTPS to reach a NAS from outside your home network.

## What it can do

Ask in plain words, such as "refresh my subscriptions, download everything new and retry what fails".

- **Sign in** with the account the app has saved. The desktop app can also restore ASMR.one, Hanime1, DLsite Play, Jellyfin and Emby sign-ins. Answers never contain a password or token.
- **Subscriptions**: refresh, list new videos, download what is missing, add or remove authors and playlists, import followed authors.
- **Downloads**: download by link (an author or playlist link stands for all its videos), follow progress and errors, retry, cancel, confirm the waiting list, find out why a video was not downloaded.
- **Repair**: scan a folder, match files automatically, rename them and add covers and NFO files. Existing files are never overwritten.
- **Library**: search downloaded videos and find records whose file is no longer there.
- **Feedback**: read diagnostics and report bugs (see below).

An agent cannot delete video files or library records. Long work runs in the background while the agent follows it; turning the switch off or quitting the app stops it. The card lists the last few calls.

While the desktop app is connected to a NAS, downloads and the library are the NAS's; subscriptions, sign-ins and repair stay on this device. To repair files on the NAS, connect the agent to the NAS's own address.

### Files that were not matched

Files a scan could not match can be tried once more: several readings of the name are searched on iwara.tv and iwara.ai, and the length of the video is compared. Only certain matches are taken. A video of a clearly different length is never taken, and doubtful files list candidates for you or the agent to choose from. Comparing lengths needs ffmpeg; without it only titles decide.

## Reporting bugs automatically

When an agent finds what looks like a bug, by default it only writes a draft and a GitHub link with the form filled in. You send it yourself.

With "Let agents post bug reports" on, it can post publicly on IwaraTool's GitHub page:

- Reports use your GitHub account: on the desktop the `gh` program you are signed in to, or a classic token with `public_repo`; on a NAS the token is needed.
- Similar reports are looked up first. The same fault is never posted twice, and at most 3 reports go out in 24 hours.
- Accounts, tokens and user names from the app are removed. Agents are told not to mention video titles or file names, but they write the text themselves; keep this off if that worries you.
