# Usage Guide

[简体中文](./usage.md) | [日本語](./usage_ja.md) | [Back to README](../../readme.md)

Details that go beyond the README's quick start.

## Layout

On a wide window the sidebar on the left holds the five main pages at the top — Home, Subscriptions, Search, Downloads and Library — and Tools, Settings and the account at its foot. Drag the sidebar's right edge to widen it (with labels) or narrow it; the width is remembered, and the button at the top folds it away. Narrow windows and phones use a bottom bar instead, and the menu button at the top left (or a swipe from the left edge) opens a drawer laid out like the sidebar.

Tools is a hub: download rules, the Repair Center, the upload compressor and the cover preview are listed on the left and the chosen one is shown on the right. Phones have no Repair or Tools; rules and settings open from the account panel as full-screen pages.

The current site's name is at the top of the sidebar. Click it to change the site and the content filter, as described under [Several sites](#several-sites). The account panel also offers sign-in, site selection and theme controls.

## Several sites

The app browses Iwara (iwara.tv and iwara.ai), Hanime1, ASMR.one, DLsite Play and your own Jellyfin or Emby server. Click the site's name at the top of the sidebar to open the site menu. On a phone, tap the name at the top of Home or Subscriptions, or the one that starts the search options. Choosing a site on a page all sites share, such as Downloads or the Library, opens that site's Home.

The menu lists only the sites you use: iwara.tv and iwara.ai to begin with. Choose **Manage sites…** in the menu or open **Settings → Manage sites** to:

- **Turn a site on or off.** Each row says whether you are signed in there and what is still missing. A site that is off leaves the menu and the settings list, and what plays from it stops. Your downloads, saves and subscriptions stay. When you turn it on again, a saved sign-in comes back by itself. Only Hanime1 signs out when you turn it off. You can also take iwara.tv or iwara.ai out of the menu: its links, downloads and subscriptions go on working.
- **Change the order.** The menu and the site shortcut both follow it.
- **Open a site's settings.** Each row leads to the site's own page with its account, quality and Home rows.

The **Content filter** in the menu applies to Iwara, ASMR.one and DLsite Play together. Hanime1 is always 18+, and Jellyfin and Emby follow the server's own rules, so the menu leaves the filter out while you browse them.

**Search on with another site.** After you change sites, **Search “…” here too** appears under the search field. Select it to look for the same words on this site, or × to dismiss it. When a search finds nothing, the other sites in your menu are listed below it; choose one to look for the same words there. Links and lists of tags are not taken along, and a circle or voice actor is looked up by name on a video site.

## Signing in to Iwara

Turn on the account under **Settings → Iwara** and enter your user name or e-mail and password.

If the app says that Iwara asks for a check in a browser, or turns away your IP address, Cloudflare stopped the route you are on. That has nothing to do with your account: try another proxy node. Your subscribed videos are not marked as unavailable meanwhile.

If only the sign-in is stopped and it works in your browser, choose **Use a token**: sign in at www.iwara.tv there and copy the value of `token` from **Application → Local storage** in the developer tools. It is as good as your password, so share it with nobody. Signing in this way removes a password saved earlier, and once the token expires you paste a new one.

## Guest mode

You can browse public posts on Iwara and Hanime1 without signing in. Home hides account rows until you sign in, then restores their order. If your layout contains only account rows, Home shows a public feed while you browse as a guest.

- **Save videos locally** with the bookmark on a video page or select multiple videos and choose **Save locally**. In **Subscriptions → Local saves**, search all saved titles, creators and IDs. Saving a video again keeps its place. You can undo a single removal. Removing several videos requires confirmation. Downloads and website lists stay intact.
- **Resume playback** from the last position shown on the video page. A bar along the bottom of the cover shows progress. Choose **Start over** when playback resumes to go back to the beginning. If the mini player is enabled, enlarging it returns to the original site. Under **Settings → Browsing**, you can turn off progress tracking or clear positions for all sites. Clearing positions keeps your saves, downloads and watched marks.
- **Device and session storage**. Signing in or connecting to a NAS leaves local saves and playback positions on this device. In the server web interface, local saves, follows, search history and playback positions last for the current session only.

## Iwara Home and content rating

After sign-in, the default Home rows are My subscriptions, Hot videos and Hot images. Click a row’s title to fold it. Each row shows its last update time. Switch between trending, popular and newest in either public row. Use the row’s ⋮ menu to refresh it or download what it shows with the chosen rule. "More in Search" opens Search with the matching type, tag or keyword and sort, and "More" on My subscriptions opens the full paged grid.

Select **Customize Home** at the top right of Home (in the **⋮** menu on a phone) or go to **Settings → Iwara → Home rows**. Show, hide, reorder or rename rows. You can add videos and images by tag, creator or keyword and choose a sort order for each row. Iwara shows cached rows immediately. It checks for updates in the background after the interval under **Settings → Iwara → Home cache**. The default is 15 minutes. Set it to 0 for manual refresh only.

Click a cover to open its detail page. Wide windows show recent uploads by the creator and related videos to the right of the player. Image posts show the whole set. Configure cover clicks and double-clicks in Settings → Browsing → Clicks on covers; Hanime1 videos have their own click setting, which opens the video page by default. Home, Search and Subscriptions share the cover-size setting (Ctrl+= / Ctrl+- / Ctrl+0).

On Android, hold the video to play at 2× until you release. Double-tap the left or right side to skip back or forward 5 seconds. Swipe vertically on the left for app brightness or on the right for player volume. On desktop, click the video or press Space while the player is focused to play or pause, and use the skip buttons to jump 5 seconds. Playback settings include speeds from 0.5× to 2×, looping, filling the frame and a sleep timer (15 / 30 / 60 minutes or the end of the video), as well as A-B loop and time bookmarks. The volume you set stays the same in the mini player and the next video. To listen to a video like ASMR, turn on **Listen mode** (playback settings or Settings → Browsing): the sound goes on when you lock the screen or leave the app, no picture-in-picture window opens, the screen may turn off and the notification pauses or stops it. On phones and tablets fullscreen follows the video's shape (portrait videos stay upright); the rotate button in the player bar turns it by hand, and playback settings can keep fullscreen always landscape or always portrait.

Wide screens show scopes and sort orders directly. Use **Search options** to hide or show them. You can still browse and turn pages with the options hidden.

The content rating applies to Home and Iwara search and is remembered (Ctrl+Shift+R cycles it). `/videos` and `/images` are filtered by the server with `rating=general|ecchi`; text search (`/search`) ignores the parameter, so with SFW / NSFW each request takes 100 results and filters them locally, reading further pages (up to 4) while fewer than about 24 remain. Oreno3D results carry no rating. The page shown at launch is chosen in Settings → System → Window and startup (Home by default).

## Shortcuts and Back

Every shortcut is listed and can be changed in Settings → Keyboard shortcuts: click a button and press the new keys; Esc cancels, Backspace clears. Defaults: Ctrl+1 to Ctrl+9 go to Home, Subscriptions, Search, Downloads, Repair, Library, Rules, Settings and Tools; Ctrl+, opens Settings; Ctrl+Tab / Ctrl+Shift+Tab switch pages; Esc or Alt+← goes back; Ctrl+Shift+R cycles the content rating; Ctrl+Shift+S goes round the sites in the site menu; Ctrl+Shift+L toggles dark mode; Ctrl+= / Ctrl+- / Ctrl+0 change the cover size; F11 toggles full screen; Ctrl+Q quits.

**macOS**: Ctrl above is ⌘ (Command) on a Mac, and a few defaults follow Mac habits: ⌃Tab / ⌃⇧Tab switch pages, ⌃⌘F toggles full screen, ⌘W closes the window and ⌘M minimizes it. Settings shows the ⌘ ⌥ ⌃ ⇧ symbols. A two-finger swipe to the right on the trackpad goes back (not when the content under the pointer scrolls sideways itself).

Back (the arrow in the page header, Esc, Alt+←, the Mac trackpad swipe or a phone's back key) is remembered per page: open a post from Home, wander to Search through the sidebar and come back, and Back still returns to Home's list. Switching pages with the sidebar or Ctrl+1… is not a step; when you arrive from another page (a search result's details, an author page), Back returns to where you came from.

## iwara.tv and iwara.ai

iwara.tv and iwara.ai share an account. Switch in the site menu or press Ctrl+Shift+S (⌘⇧S on Mac). The app starts with iwara.tv and remembers the site you browsed last. Each site has its own Home cache. Oreno3D indexes only iwara.tv, so Search uses Iwara on iwara.ai.

Switching sites closes video and creator pages from the previous site. Library entries and downloads keep their original site. You can subscribe to the same creator on each site. Subscriptions shows the current site’s list, and scheduled refreshes check each subscription on its own site.

## Downloads

Paste one or more video, author, playlist or search links into the field at the top (the button inside it pastes the clipboard) and click Download. A sheet lists what will be queued and with which rule; change the rule there and tick "Remember for this page" if you like. Tasks are rows with cover, title, progress and state, grouped as All / Downloading / Queued / Failed / Completed / Cancelled and filterable by keyword. The header's "⋮" menu retries failed tasks, cancels all, restores cancelled ones and clears completed ones; the log button opens the download log. Clicking a completed task opens its folder or player, as set in Settings → Downloads → Download behavior.

Creators, playlists, several selected videos and ASMR.one works first go on the waiting list at the top of this page and download once you confirm them; a single video starts at once by default. The list shows how many videos of each batch would download and how many are skipped, and confirms whole batches. Open a batch to see where each video would be saved or why it is skipped, tick what you want and click Confirm; the rest of the batch leaves the list. Videos that the rule stops, or that were downloaded before and moved away, can be ticked too: they download without the rule's filters. You can also choose another rule there, and the batch is checked again at once. A task that shows as Skipped in the task list has a "Download anyway" button.

The built-in downloader fetches files over 8 MiB from servers that support ranges over several connections at once (Settings → Downloads → Concurrent downloads → Connections per file, 4 by default) and resumes part by part after an interruption or failure; aria2 downloads are not affected.

## Subscriptions

Sign in to Iwara and select **Liked videos** in the header (**Likes** or the heart icon on a narrow screen). The list follows the current Iwara site and content filter. Filter loaded videos by title or creator, select several to download or open one to remove its like. The list updates when you return.

Subscriptions holds authors and playlists (the account's feed is "My subscriptions" on Home). A wide window shows two panes: on the left the subscriptions (avatar, name, not-downloaded count and a "new" badge; searchable and sortable), on the right the chosen one's works as a grid with title search, a state filter, sort and cover size. "Download shown / Download selected" picks a rule in the download sheet; everything else (download new, select all, mark as seen, mark as moved, restore moved, refresh, author page, delete the subscription) is in the "⋮" menu. Drag the divider between the panes; its position is remembered. On phones an overview lists each subscription with its latest works; tap one to open it. The header adds subscriptions, refreshes all and imports the authors you follow on Iwara.

A work the site no longer gives (its author made it private, for example) is marked "Unavailable". One you downloaded before is marked "Downloaded" as well, and both filters find it. Its page still plays your saved copy.

Covers of subscription works are cached locally by themselves: when the API returns only a stub without a cover address, the work's details are fetched for the cover and the address is remembered.

## Library

The Library lists every download record as a list or as covers: on wide windows the list is a table (columns are chosen by the available width; click a header to sort), on phones rows with thumbnails. Search titles, authors or all fields, filter by state, choose a scope (all, recently downloaded, unwatched, by author) and filter by tags — read from the NFO beside the video (`<file name>.nfo`, or `movie.nfo` in the same folder) or, without one, from the Iwara tags saved at download.

Selecting a record shows it on the right (its own page on phones): a cover stage (enlarge it, page through), a play button that plays the local copy in the built-in player, Previous / Next and Autoplay (following the current filter and sort), and the NFO's tags, plot and people. Its "Manage" menu marks it watched or unwatched, edits the details, renames the file, relocates it (after the file was moved by hand) and deletes the record. A deleted record leaves the list at once and can be restored from the notice for 6 seconds. Long-press a downloaded video to play it in the app or in an external player. The header's "⋮" menu exports CSV, clears records of moved files and more.

## Play history

Plays on every site go into one history on this device: Iwara, Hanime1, ASMR.one, DLsite Play, Jellyfin and Emby alike. Open it with **Play history** at the top of the Library. It stays on this device: it is not uploaded or synced, and backups include it.

- **By item**: one row per video or work, with where you stopped (the track, for audio), the site and when you last played it, grouped into today, yesterday, this week and earlier. Filter by site, search titles, authors or tracks, and open or remove a row from its **⋮** menu.
- **Timeline**: every play, day by day, with its start and end and how long you really played it (skipped parts do not count). Each day shows its total and, when you played on more than one site, the time on each.
- **Statistics**: how long you played in the last 7 days, the last 30 days or in all, with a bar per day (or week, or month), and the works, circles and authors you played most. It can be filtered by site.
- **Export**: the export button at the top (on phones in the ⋮ menu) saves what is listed (for the site and search chosen, not only the rows shown so far) as a CSV file for Excel and the like: a row for each video or work in **By item**, a row for each play in **Timeline** and **Statistics** (there of all time, whatever period is shown).
- **The way there**: under each row, a line names the pages you went through before playing it, such as “Search “dance” (Iwara) › Kumo Studio”. Click a step to go back there; a search step runs that search again on its site. Playing something again from the history keeps its original way there.
- **Continue**: the **Continue watching** row (**Continue listening** on audio sites) at the top of Home lists what you have not finished; its small × removes one. An audio work's page offers **Continue · track N/M**, and the desktop app puts the audio work you left unfinished back in the audio bar, paused, at start-up.

Under **Settings → History and privacy** you can stop recording, hide the Continue row, choose the sites recorded or clear the history. **Privacy mode** there keeps titles off the system's media controls and notification (they show the app's name instead) and, on Android, blanks the app's preview in recent apps.

## Rules per page

Each page uses its own download rule: change the rule in the download sheet and tick "Remember for this page" to change only that page. "Rule per page" at the top of Tools → Download rules sets the rule of Subscriptions, Search, video details, Home and Downloads links in one place. Pages set to "Follow the default" use the default rule marked ● ("Set as default" in the rule editor).

The rule editor has the rule selector and a New button at the top, then the name, the filename template (a sample file name, the editable full template, the Presets and Insert a field menus and Validate), the metadata filters (likes, views, date, tags, title keywords) and more; switching rules with unsaved changes asks first. Tag suggestions in Chinese, English and Japanese appear under the tag field.

The first start adds an editable "Temporary download" rule: it saves to `temp_video/{title}_{id}.mp4` in the download folder and writes no history. Search and video details use it by default; Subscriptions, Home and Downloads follow the default rule. Temporary downloads do not count as downloaded, but playing from a details page still finds them first instead of streaming.

## Author pages, subscription state and likes

"Author page" from a search result, a Home card, a details page or Subscriptions opens the author page in the app (video and image tabs, paging, batch download of a selection). The author page, a subscription's details and the details page's author card show two badges — "Subscribed in this app / Not subscribed in this app" and "Followed on Iwara / Not followed on Iwara / Not signed in" — with buttons to subscribe or unsubscribe in the app and to follow or unfollow on Iwara. Oreno3D results whose Iwara account is unknown can still open the source site's author page in the browser.

The details page's Like button likes or un-likes a video or image post after sign-in, updating the count at once.

## Repair Center

Tools → Repair changes existing videos in five steps: folder → naming rule and options → scan and preview → run → result. "Rename in place" (the default) keeps each file in its folder and applies only the file-name part of the rule; to move files by folder rules such as `{author}/`, choose "Organize into an output folder" (empty means the scanned folder). Scan results arrive in batches, each row with a state badge and "original path → target path"; ✎ looks a row up again by Iwara ID or link. A video its author has since made private or removed is repaired from the title, author and date this device kept, if a subscription or the download history has it; the row says that the live lookup failed. Conflicts are skipped and existing files are never overwritten. To only add download records, turn off renaming, covers and NFO and keep "Add to history". Pick folders with Browse or type the path (drag and drop is not supported).

## Search

In Iwara Search, choose the source (Iwara or Oreno3D) and enter a keyword. The controls below switch between videos, images, authors, tags and playlists. They also let you change the sort order, filters and cover size.

Paste a link to an Iwara video, image post, profile or playlist. If you have enabled Hanime1, you can also paste its video and search links. Press Enter or select the button naming the target site to open the link. After following a tag or creator search from a video, use Back to return to that video.

The window keeps your draft, filters, results page and scroll position separately for each site, and you can [go on with the same words](#several-sites) after changing sites. Each site has its own saved searches and history. Older Iwara text searches without a site appear under iwara.tv.

- **Keywords and tags** keep separate drafts. Iwara remembers the text, order and local filters for each scope in this window. Sort video results by newest, relevance, views or likes. Put an exact phrase in double quotes or leave the field empty to browse. The Tags scope offers Chinese, English and Japanese suggestions. Separate tags with commas to find videos matching all of them.
- **Download marks** come from the NAS’s records, files and tasks while connected to [IwaraTool on a NAS](./web_en.md). After disconnecting, they follow local history again. “Downloaded” means the file is present, “Moved” means its path is gone and “On NAS” means a remote aria2 saved it. Oreno3D results are checked once their Iwara ID is known.
- **Authors**: author results open the author page in the app.

### Quick search

Select the magnifying glass with a star or select Search again in the navigation bar. On desktop, press `⌘K` on macOS or `Ctrl+K` elsewhere to open it from another page. Dismissing the dialog preserves your page and draft.

- **Save** a query by choosing your filters in Search, opening Quick search and naming it under **Save current search**. You can also select the star beside a recent search. Iwara remembers the source, scope, sort order and local filters. Each run uses the current content rating. Hanime1 categories, charts and tag combinations work without a keyword.
- **Run** a saved or recent search by selecting it. Filter the list by name, keyword or tag. Enter an exact saved name and press Enter to run it. Other text starts a new video search. On desktop, use ↑ and ↓ to pick a row before pressing Enter.
- **Change keyword** in the **⋮** menu reuses the filters once with another keyword. The menu also lets you rename or remove a search or replace its filters with the current ones.
- **Manage search history** from the clock in the dialog or **Settings → Search**. The history limit applies across sites. Clearing the current site's history or reducing the limit leaves saved searches intact. Saved searches stay on this device. In the web interface they last for the current session only.

### Hanime1 (18+, experimental)

Hanime1 is off by default. Turn it on in **Settings → Manage sites**, then choose it in the site menu, which works even with SFW selected. Hanime1 stays at 18+, and the other sites keep their previous rating. Turning it off in the same place signs you out of it on this device. Hanime1 has its own account, Home layout and playback and download quality; appearance, proxy, download folder and NAS connection are shared with the other sites.

- **Home** shows All videos and Rankings by default. Switch between uploads and releases or daily, weekly and monthly rankings. More opens Search with the same filters. After sign-in, the Subscription updates row appears in its saved position if enabled. More on that row opens Subscriptions. Signing out preserves your layout.
- **Customize Home** lets you reorder, hide or rename rows and add one by keyword, category and sort order. For a weekly MMD row, choose Custom search, select the weekly ranking and MMD, then select Done and Save. Back while editing cancels just that edit.
- **Search** accepts keywords, creator names, individual links such as `https://hanime1.me/watch?v=<numeric ID>` and search links from the site. Wide screens show categories and sort orders directly. Narrow screens use a category button next to the sort menu. Quick search lets you save and reuse these filters. Each site retains its filters and page during the session. Cross-site creator search uses display names, which may identify different people.
- **Categories & tags** opens a dialog for date ranges, year and month, duration and multiple tags. All tags must match by default. Choose Match any tag to broaden the search. Apply updates the results. Closing the dialog discards the draft. Remove individual conditions above the results or clear the filters to keep the keyword and sort order.
- The detail page plays public MP4 renditions and shows related videos. Change resolution in the player. The download button next to a playlist adds the other videos to the usual download flow. The Downloads page accepts individual video links.
- The download button reflects the current page rule. **Temporary download** (**Temp** on small screens) saves the file outside the library. **Download** adds the file to the library when complete. **Mark only** records the download without saving a file.
- Set Hanime1 playback and download quality under **Settings → Hanime1**. Each defaults to the highest available resolution. You can select 1080p, 720p or 480p. If that resolution is missing, the app picks the next lower resolution or the lowest one available if all are higher.
- **Versions.** Some films come in several versions on the site. **Version** under the title lists them: select one to switch, and a video that is playing goes on from the same second. The download icon at the end adds all of them. Each version has its own file, library record and resume position, with the ID written as `hanime1-<ID>-v1` and the version's name after the title. The main version keeps its plain ID. A link from the site with `&var=v1` leads straight to that version. When you are connected to a NAS, update IwaraTool there too.
- **Site address.** Hanime1 has two addresses, `hanimeone.me` and `hanime1.me`, with the same films and accounts. The app uses `hanimeone.me`, which also lets Japanese IP addresses in. If your network does not reach it, choose the other under **Settings → Hanime1 → Site address**; you stay signed in. **Test the addresses** shows how fast each one answers, or why it does not. Links from either can be pasted. When connected to a NAS, downloads follow the NAS's own setting.
- **Simplified and traditional subtitles.** Films with Chinese subtitles often have a file for each script. The app takes the simplified one when its interface is in Chinese and the traditional one otherwise. Change it under **Settings → Hanime1 → Chinese subtitles** or with **Subtitles** on the video page; it applies to playing and downloading from then on. Files you already have stay as they are. Downloads on a NAS follow the NAS's own setting.
- **Library** can show all sites together. The site filter also limits authors, tags, autoplay, counts and CSV exports. It works independently of the site you browse.
- Local and NAS records store the original site, native ID and link. Hanime1 filenames, queue entries and resume positions use `hanime1-<ID>` to avoid collisions with Iwara. The upgrade identifies older Iwara records using saved metadata and links, defaulting to iwara.tv when neither identifies the site. See [NAS import](web_en.md).
- When connected, the NAS library stores watched status. The built-in player keeps resume positions on the current device. They do not sync across devices.

#### Hanime1 account, saved videos and subscriptions

**Start as a guest.** You can search, play and download public videos as soon as you switch to Hanime1. A video page shows the site's comments below the video: choose **View all comments** to page through them and **Show replies** to open replies. Comments are read-only in the app.

- On a video page, select **Local saves** or **Local follows** next to the creator. Choose **View** in the confirmation or open **Subscriptions** from the sidebar. You can undo a removal. Saving a video keeps its details. Download the file separately to watch offline.
- Select a creator under **Local follows** to search public videos by display name. Only exact credits appear. Creators with the same name can share results, and a name change can hide updates. Following a creator does not start automatic downloads.
- The app stores both lists by site in your profile’s `history.db`. They stay on the device when you connect to a NAS or sign in. After signing in, find them under **Subscriptions → On device**. In the server web interface, **Session follows** and **Session saves** last only for the current session.

**Sign in for the Hanime1 feed, Watch later and playlists.**

1. Choose **Sign in** in the account panel or **Sign in to Hanime1** under **Settings → Hanime1**. On macOS and Android 9 or later, choose **Site login**, complete verification on the site's page and choose **Done**.
2. If you already use a browser, sign in through Google or have no sign-in window, import your own `hanime1_session` manually. In the native app, **Import session** also accepts a Hanime1 Cookie header and keeps only login cookies. The app never reads your browser profile. Keep this session private like a password.
3. Sign-in lasts for the current session by default. **Save this session on this device** uses secure system storage. If the site expires the session, sign in again. After reconnecting or unlocking secure storage, choose **Retry saved login** in account settings. Signing out of Hanime1 keeps local lists, downloads and your Iwara login.
4. Open a video and choose **Save** to add it to **Watch later** or a playlist. Choose a checked item to remove it. The site may make a new playlist public. Right-click or long-press a video card for a shortcut to Watch later. After removing a video from the Watch later grid, you can select **Undo**. While signed in, you can also select **Local saves** separately in the video’s save menu.
5. Select **Follow & subscribe** on a video. Choose **View feed** in the confirmation or open **Subscriptions** in the sidebar. Pick a creator on the left or above the videos on narrow screens. The app asks before unfollowing. Following creators on Hanime1 does not schedule downloads.
6. Open **Subscriptions → Saved** for Watch later and Playlists. On narrow screens, use the Saved button or playlist icon. Back restores the selected creator. Both Subscriptions and Saved support filtering loaded videos and selecting multiple videos to download.

Public search, playback and downloads use a separate anonymous session. The app reports verification requests, page changes and missing public files. The static WebAssembly app and the standard offline demo do not connect to Hanime1. Run `pixi run demo-guest` from source to try guest mode or `pixi run demo-dual` to try simulated accounts.

### ASMR.one audio works (optional)

ASMR.one hosts doujin audio works and is off by default. Turn it on in **Settings → Manage sites**, then choose it in the site menu. Works follow the current content rating: SFW shows all-ages works only, NSFW shows R-15 and R-18 works only, and All shows everything.

- **Home** has five rows: Popular, Newest, Top rated, With subtitles and Something to listen to. Each row has its own sort tabs. **More in Search** keeps the sort.
- **Search** covers Works, Circles & voice actors, and Tags. Sort works by date added, release date, sales, rating, reviews or at random. Choose **Subtitles only** to hide works without subtitles. Search for an RJ code such as `RJ01234567` to find that work directly.
- **The work page** shows the cover, circle, voice actors, tags and rating. Tap a circle or voice actor to search for them, or the bell beside them to follow them on this device. Below is the work's own file tree: tap a track to play from there, or a picture, script or subtitle to preview it; the arrows lead to the previous or next one. Subtitles show line by line with their times, and tapping a line plays its track from there. Tracks heard in part say where you stopped, and the one you left off at stands out in color. In a text you can change the size, center it or align it left, see a subtitle file as written, copy everything, and choose another encoding if it looks garbled. The magnifier beside the title (or Ctrl+F, ⌘F on macOS) finds words in the file: every match is marked, and the arrows or Enter lead through them. Upper and lower case, full and half width, and hiragana and katakana count as the same. On a computer a PDF opens in the system's program. To download, choose **Download…**: tick boxes appear beside the files; tick files or whole folders and choose **Download (n)**. Similar works are at the bottom.
- **Playback** shows an audio bar at the bottom that keeps playing as you move between pages. Tap it for the full player: on a wide screen the cover is in the middle of the left side, with subtitles, queue or bookmarks on the right; on an upright one the cover is at the top and the subtitles run below it. Volume, the A-B loop and the bookmark button are above the seek bar; the playback buttons are below it, with the play order at one end and the sleep timer at the other. On a phone held upright, the three buttons on the right above the seek bar show subtitles, queue or bookmarks in place of the cover, and a second tap brings it back; pull the cover or the title down to close the player. Speed, floating lyrics, the background, the work page and stop are under **More** at the top right. **Play order** offers in order, repeat the queue, repeat this track and shuffle. Shuffle leaves the current track playing and puts the others in a random order after it, which the queue shows; once all have played it starts over with a new order. The queue opens at the track that is playing. Each track remembers where you stopped (after 5 seconds) and resumes there. On phones, playback continues with the screen locked or the app in the background.
- **Lyrics**: when a work includes LRC, VTT, SRT or ASS subtitles, the lines follow the track. Swipe, drag or scroll them and the middle line stands out with its time; when your hand stops, the list stops on that line, and playback then continues from it. Tapping a line plays from it too. The magnifier at the top right of the lyrics (also under **More** in portrait) finds lines by the words in them; tap one to play from there. After a longer jump a **Back to …** button appears for a moment, in case you moved them by accident.
- **Sleep timer and speed**: the timer offers 15, 30, 45, 60 or 90 minutes, or the end of the track. A timer in minutes lets the sound fade over the last 20 seconds; the volume is back as it was once playback stops. Speeds go from 0.5× to 2× with the lyrics in step, and return to 1× when the app closes. On a wide screen the speed button is above the seek bar.
- **Player background**: a blurred picture lies behind the player. By default it is the picture with the most pixels among the work's own, or the cover if it has none. To change it, use the picture button at the top right on a wide screen, or **More → Player background** on an upright one: take the cover, any picture of the work, any picture on this device, or none, and set how blurred and how dimmed it is. **This work** is for the current work only; **All works** is for the others. A work's own setting comes first, then the one for all works, then the default. **Use behind the player** in the preview of a work's picture sets it for that work too. A picture from this device is copied into the app, so it still shows after the original is deleted.
- **Subtitle file and timing**: when the lines are off or belong to something else, use the tune button at the top right of the lyrics (also under More in portrait). Take another of the work's subtitle files, or move all lines earlier or later; both are kept for that track. You can also open an LRC, VTT, SRT or ASS file from this device for now; it is forgotten when the app closes. Tracks without subtitles can take one the same way.
- **Desktop lyrics / floating lyrics**: the lyrics button on the audio bar or in the full player (under **More** on a phone held upright) keeps the current subtitle line above other windows. It shows only the current line unless you turn on “Show the next line” in the same button's menu. On a computer it is a small transparent window you can drag; its buttons show when the pointer is over it. On a phone it shows once you leave the app and can be dragged anywhere on the screen; the first time you need to allow “Display over other apps” in the system settings. Size, color and place are remembered. While it is locked, clicks go to what is behind it; on a computer, unlock it from the same button's menu.
- **A-B loop and time bookmarks**: press **A-B** once for the start and again for the end, and that part repeats; a third press ends it. The bookmark button beside it marks the current moment, named after the subtitle line if there is one. Bookmarks are listed in the player's **Bookmarks** tab and on the work page; click one to play from there, and edit its note as you like. The video player has both in its playback settings menu. Bookmarks stay on this device, and clearing the play history does not delete them.
- **Downloads** put the chosen files of a work in one batch, named after its RJ code and title. Files go into the **Work folder** template (default `ASMR/{rjid} {title}`), keeping the work's own subfolders. Each work folder also gets `folder.jpg` and `work.json`. Downloading on this device, work files always use the built-in downloader, even with aria2 on: direct connections only go to public addresses, while with a download proxy the proxy decides where it connects. With remote downloads on, the files go to the remote aria2 and straight into the work folder there; before handing one over, this device follows its address hop by hop and gives aria2 only the final public address. With the remote folder mounted here, `work.json` is written too. When you queue whole works from Home or search results, the app takes the tracks in one format from **Preferred formats**, plus subtitles, texts and images as set.
- **Library** shows each work as one row. Select it to play offline (lyrics come from the downloaded subtitles), open the work folder or open the work page. Removing the row removes the records of all its files. Downloads also accepts links such as `https://asmr.one/work/RJ…`.
- **Add audio you already have**: choose **Add audio folders** from the library's **⋮** menu, then pick a folder. Every folder in it (at any depth) whose name holds an RJ code is listed as a work; tick the ones to add, and they play from the library with lyrics and resume where you stopped. The files stay where they are: nothing is moved, renamed or written there. With **Get the details from ASMR.one** on, the title, circle, voice actors, rating and cover are looked up by the RJ code, and the files are matched with those on the site, so the work page shows them as downloaded. If the site does not have the work, or ASMR.one is turned off, the folder's name is the title and the work counts as 18+; turn the site on later and add the folder again to complete it. After moving a folder, add it again at its new place: watched marks, bookmarks and positions are kept. On a phone, the first use asks for access to all files. The entry is hidden while the app is connected to a NAS.
- **Subscriptions → Local saves / Local follows** list your saved works, and works by the circles and voice actors you follow, newest release first. These lists stay on this device.
- **The ASMR.one account** is separate from your Iwara and Hanime1 sign-ins: on ASMR.one the sidebar and **Account and preferences** show only the ASMR.one account, or **Guest** when you are not signed in. You can browse, listen and download without one. Once signed in (from **Account and preferences** or **Settings → ASMR.one**, with your site user name and password), **Subscriptions** adds **Marks** (want to listen, listening, listened and so on), **Playlists** (including **Liked**) and **For you**, all following the content rating. A work's page adds **My marks** under its buttons: set its listening mark, give it one to five stars (click the current star again to clear it) and add it to or remove it from your playlists. Each change is saved on ASMR.one at once. Playing a work that has no mark yet marks it **Listening**; turn this off in **Settings → ASMR.one**. The password goes only to ASMR.one and is never stored; with **Stay signed in on this device**, the sign-in the site returns is kept in the system's secure storage and restored at the next start.
- In **Settings → ASMR.one**, choose a server. **Automatic** uses a mirror that answers; **Test mirrors** helps you pick one by hand.
- If you run your own Kikoeru, choose **Self-hosted Kikoeru server** there, enter its address (what you open in a browser, such as `http://192.168.1.10:8888`; a link to any of its pages works too) and press **Test the server**. Browsing, search, playback, downloads and the account then use that server, and the sidebar calls the site **Kikoeru**; a server on your own network is reached directly, never through the proxy. Works are still known by their RJ code, so follows, saves and the library carry over; what only ASMR.one has (recommendations, similar works, playlists and the subtitles filter) is not shown. If the server asks for a sign-in, sign in under **Settings → ASMR.one**; each server keeps its own. Finish the downloads of a work before switching servers, and when a NAS downloads for you, choose the same server there.
- The same card holds the preferred formats, extra files, and the work folder template (`{rjid}`, `{title}`, `{circle}` and `{cv}` are replaced; a template without `{rjid}` gets the RJ code added at its end, so works with the same title stay apart).
- With a NAS, update both the app and the NAS to v1.6.0 or later and enable ASMR.one on both.

### Audio works bought on DLsite Play (optional)

If you bought audio works on DLsite, sign in with your own account to browse, search and listen to them online in the app. It is off by default: turn on DLsite Play in **Settings → Manage sites**, select **Sign in** in the message that appears (or the row itself) to open its settings, then choose **Sign in to DLsite Play**.

> This is not an official DLsite app. DLsite's [terms of use](https://www.dlsite.com/home/user/regulations) allow using works only in the ways it provides, and let it suspend accounts that break them. They do not say how they treat other players, so decide for yourself whether to use this.

- **Signing in**: the packaged apps for macOS and Android 9 or later offer **Site login**: sign in on DLsite's own page, then press **Done**. For Google and other services, or where there is no sign-in window, sign in to DLsite Play in your browser and paste its `__DLsite_SID` cookie under **Import session**. The app never handles your password and keeps only this one cookie, in the system's secure storage if you choose **Stay signed in on this device**. Signing out forgets the sign-in on this device only; the session itself lasts at DLsite until it expires (about 60 days).
- **Home** has two rows: your purchases (recently bought or newly released) and the ones you have not played yet on this device. After buying something, refresh the page or choose **Read the purchases again** in **Settings → DLsite Play**.
- **Search** looks only through the audio works you bought, and lists them all when the box is empty. View works, circles and voice actors or tags, show only voice works or music, and sort by purchase date, release date, title, circle or at random. Works follow the content rating here too.
- **Playing** works as on ASMR.one: the audio bar, lyrics, A-B loop, bookmarks, sleep timer, speed, background (the cover by default), resume and play history. The sound is the MP3 that DLsite prepares for playing on the web.
- **Subscriptions → Local saves / Local follows** keep works, circles and voice actors on this device only.
- **Online listening only**: nothing is downloaded and nothing in your account is changed. Videos, pictures, PDFs and manga do not open in the app; choose **Open in browser** on the work's page.
- It needs the app itself: the NAS web interface, the offline demo and the static web demo do not offer it.

### Translating the subtitles of audio works (optional)

While an audio work plays, an AI service of your choice can translate its subtitles into Simplified Chinese, Traditional Chinese, English or Japanese. This is off by default; no line is sent before you set a service up and press **Translate**.

- **Setting it up**: choose **Set up a service…** in **Settings → Browsing → Subtitle translation**, or the tune button at the top right of the lyrics and then **Translate subtitles…**. Enter the address (OpenAI's `https://api.openai.com/v1` by default) and your API key, press **List the models**, pick one, and press **Try and use**: the app has the model translate one fixed short sentence and saves the service only when that works. If a service lists no models, enter the model's name yourself; if it asks for no key, leave the key empty.
- **Which services**: OpenAI, and any other that offers the Responses API (`/v1/responses`) with tool calls, including gateways and models running on a computer of yours. Services that only offer Chat Completions do not work. Addresses in your home network are reached directly, not through the proxy; with an `http://` address the key and the text cross the network unencrypted.
- **What is sent**: only the text of the subtitle and the language you want, to that service. No title, work number, file name, account or history goes along; as on any site, your IP address can be seen. Requests to OpenAI ask it not to store them; how the service handles them is up to its own terms.
- **Translating**: press the translate button at the top right of the lyrics (also under **More** in portrait). Choose the language, and this track or all tracks of the queue; you see the number of lines before you start. It begins with the line that is playing, and lines show as soon as they are done. You can change tracks or pages or close the player meanwhile, and stop at any time: what is translated is kept, and the next start goes on from there.
- **Showing it**: switch between **Translation**, **Both** and **Original** at any time. With **Both**, the translation is in smaller type under each line, in the floating lyrics as well. Finding a line looks in the text that shows; with **Both**, in both.
- **Cost**: the service bills the account of the key for what is used; the app estimates no prices. Translations are saved on this device and show again without asking the service; delete one in its sheet, or all of them in the settings.
- **When nothing comes back**: lines the model leaves out stay as they are. After two requests in a row without a translation (the model may decline such content), the rest is not sent, and the sheet shows what the model said; you can pick another model and go on. The service's rules decide what may be translated.
- **The key** goes only to the address it was entered for, and is kept only in the system's secure storage, never in the settings file or a backup; leave the box unticked and it is forgotten when the app closes. In the web interface of a NAS you can enter it over HTTPS or on the server itself, and it is forgotten when the page closes; the server sends the requests and keeps the translations. The WebAssembly demo page does not offer translation.

### Jellyfin and Emby (optional)

If you run a Jellyfin or Emby media server, you can browse and play its movies, series and music in the app. In **Settings → Manage sites**, choose Jellyfin or Emby and enter the server's address (such as `http://192.168.1.10:8096`): the server joins the site menu. Press **Test the server** and sign in with your user name and password on that server. Only the sign-in token the server returns is kept, never the password.

- **Home** shows Continue watching, recently added items per library, the libraries and your favorites. **Customize Home** at the top right hides and moves rows, and can add a row of one library's items in the order you choose (newest, random, last played, release date, rating, name) so a library you use most comes first.
- **Browse** libraries, folders, series, seasons, albums, collections, people, genres, studios, tags and years as sortable grids, filtered by watched, favorite, genre, tag, studio or year. Back returns you to a page as you left it.
- **Search** runs on the server. The library chip opens a searchable list so you can search just one library; click a result to open it, double-click to play it.
- **Playback** uses the original file by default and resumes where the server says you stopped; progress and watched states go back to the server. You can switch to a 1080p, 720p or 480p transcode, choose text subtitles and audio tracks, and a series keeps the subtitle language you picked.
- **Episodes**: when an episode has segment information (Jellyfin media segments, Emby intro markers, or chapters named OP / ED), a button such as **Skip intro** or **Skip credits** shows during the intro, recap or credits, or they can be skipped on their own; chapters can be jumped to from the player. At the end of an episode a card counts down to the next one, and after a few in a row it asks “Still watching?” first. Set these under **Settings → Jellyfin / Emby → Playback**. On Android, the notification and headset buttons step to the previous or next episode.
- A card's **⋮** menu plays it, marks it watched or removes it from Continue watching. **Subscriptions** lists the account's favorites, playlists and recent plays.
- **Download** from an item's page: the original file is saved under its series, album or folder in that server's own download folder, with a cover and an NFO if your rule asks for them.
- **Download a season**: the download button at the top right of a season's page takes that season; on a series page it takes the whole series, and you choose which seasons. It first lists the number of episodes and the size of each season. Episodes already downloaded, already in the task list or not allowed by the server are skipped, with a count of each. After you confirm, the rest goes to the waiting list on the Downloads page.

### Filtering after a search

Iwara's search API cannot restrict likes, views or duration up front, so Search filters afterwards: click Filter once results are in and set ranges for likes, views and duration (minutes), the upload time (from 24 hours to a year), a minimum like ratio (likes ÷ views), the orientation (portrait / landscape, judged by the video's resolution) and tags to exclude, and re-sort by likes, views, like ratio, duration or upload time; empty means no limit.

Filters apply to the results loaded on the current page and carry over when paging; the button shows how many are set and the summary reads "Found N · M after filters". Oreno3D results join once their Iwara data is resolved. Author and playlist results cannot be filtered.

### Oreno3D tag bridge

The Oreno3D bridge opens a single tag directly at `/tags/{id}` and intersects several tags on the client; `tag:<id>`, `origin:<id>`, `character:<id>` or the matching Oreno3D URL also work. Results are resolved to real Iwara videos before they open or join the queue. When an Oreno3D video's original is deleted or unreachable, the author's other works are tried to find the Iwara author; without a verifiable account the Oreno3D author page is kept rather than guessed from a display name. Tag IDs: see the [tag index](../iwara_tags.md).

## One action menu everywhere

Video menus on Home, Search, Subscriptions, author pages, a details page's related posts and the Library share one order: View details → Play → Open folder / Copy file path → Download → Open in browser / Copy link → author actions → this page's own items. Right-click on the desktop; long-press on phones for an action sheet (with "Select"). Play reads "Play local file", "Play remote file" or "Play online" depending on where the file is; downloaded videos also offer "Play in the app / Play in an external player". "Open folder" uses the real path from the download history and is hidden when the file has moved or was never recorded.

## Downloading to a NAS / remote server (aria2)

Enable aria2 RPC in Settings → Downloads → aria2, turn on "aria2 runs on another device (NAS / server)" and fill in:

- **Download folder on the aria2 device** (required): the path as aria2's machine sees it, such as `/volume1/iwara`. Filename templates apply as usual; videos are written there by the remote aria2, never into the local download folder, and there is no fallback to the built-in downloader on failure.
- **Local mount path** (optional): where the same folder is mounted here over SMB / NFS, such as `/Volumes/iwara` or `Z:\iwara`. It lets you open folders and play videos here and writes covers and NFO beside the videos.
- **HTTP address** (optional): an HTTP address the NAS serves the folder at, such as `http://nas:8080/iwara`. Without a mount, the built-in player or a custom player command (such as mpv) streams from it.

Remote downloads are marked "On NAS", apart from "Downloaded" and "Moved": they are never treated as local files and "Clear moved records" leaves them alone. In remote mode videos already on the NAS are skipped. Covers are always cached here; without a mount NFO is skipped and the remote aria2 saves the cover beside the video. "Test connection" checks that aria2 answers and the mount path works. This is the recommended setup on phones: the phone only browses and submits, and the other device downloads without the phone's background limits.

## Settings

Type part of a card title or group name in “Search settings” to find and edit settings across all groups. Separate words with spaces to show only cards that match every word.

Settings has two parts, and neither depends on the site you are browsing. **General** holds what all sites share, grouped by purpose: Appearance (theme, language, font), Browsing (content rating, clicks on covers, player, subtitle translation), History and privacy (the play history on this device, privacy mode), Network (proxy, request pacing), Downloads (the download folder and a folder per site, the NAS, behavior, concurrency, policy, aria2), Storage (data folder, backup / restore / logs / import from an older version), Search (quick search, history, limits), System (window and startup, [AI agents](mcp_en.md), FFmpeg, cover and refresh concurrency) and Keyboard shortcuts. **Sites** starts with [Manage sites](#several-sites), followed by one page for each site you use with what belongs to it alone, such as its account, quality, download folder and Home rows. Iwara's page also has its Home cache, search engine, tag bridge and automatic subscription refresh. Sites that are off are reached from Manage sites. About ends the list (version, licence, links, update checks and feedback). Every change is saved at once; text and numbers are saved when you leave the field or press Enter, and the proxy needs Apply.

**Interface font**: Settings → Appearance → Interface font is "Automatic" by default and picks the system UI fonts for the platform and interface language, such as Segoe UI + Microsoft YaHei UI on Windows and the system font + PingFang on macOS; the Japanese interface puts Japanese fonts before Chinese ones. You can also type the name of any installed font; characters it lacks fall back to the platform and system fonts. The fonts in use are listed below, and "Automatic" restores the default.

**Window and startup** (desktop): with "Keep running when the window is closed" on, closing the window minimizes to the tray on Windows (click the icon to show it, right-click to quit) and to the Dock on macOS. Launch at login and system notifications are set here too (finished and failed downloads are combined into one notice, shown in the app while its window is in front).

## Tools

Tools → Upload compressor and Cover preview run ffmpeg. With the path left empty it is looked up on PATH and in the usual install folders (Homebrew, winget, scoop, Chocolatey, the app's folder); choose it in Settings → System → FFmpeg otherwise. Install it with `brew install ffmpeg` on macOS or `winget install ffmpeg` on Windows.

- **Upload compressor**: Iwara accepts H.264 + AAC in MP4, at least 720p and at most 300 MB (600 MB for members). After you pick a video it first says what is needed: a compliant file is ready to upload; a file with only the wrong container or audio is remuxed (the picture is not re-encoded); everything else is re-encoded at a bitrate worked out from "limit × (1 − margin)". x264 two-pass is the default; hardware encoders (VideoToolbox / NVENC / Quick Sync / AMF) are faster and re-encode at a lower bitrate if the result is too large. Videos shorter than 720 on the short side are upscaled to 720p; when the size budget cannot carry the original resolution it drops to 1080p or 720p, which the compression settings can turn off. The output goes beside the source as `name_iwara.mp4`.
- **Cover preview**: after an upload Iwara offers 16 screenshots as the cover, apparently taken at the middle of 16 equal slices (duration × (2i+1)/32; a community finding, not confirmed by Iwara). Load a video to see the 16, numbered in the order of Iwara's picker; they are cropped to 3:2 like a card by default, which you can turn off to see the full frame. Move with the arrow keys, save a full-size screenshot or copy the timestamp. After compressing, run it on the finished file.

## Android

The phone app browses, searches, subscribes, downloads and plays; desktop features such as the Repair Center, Tools and opening folders are hidden. On the first start the app asks for file access: downloads and the picture cache go to the shared `Download/IwaraTool` (the cache sits in a hidden `.cache` that galleries skip, and both stay when the app is removed); settings, databases and logs stay in the app's private folder. Settings → System → "Save logs to the download folder" exports the logs. Coming back to the app with a freshly copied Iwara post or author link on the clipboard offers to open it. Every release carries the same signature, so a newer APK installs over the old one as an update.
