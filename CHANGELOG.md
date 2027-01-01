# Changelog

## 0.77.0 (beta), 1 January 2027

Changes since 0.76.0:

- **Check my connection**, for when a picture keeps stopping. It's in your account under Connection, and on the Account page of the Apple TV app.
  - **This device** takes about 8 seconds and tells you how fast it gets things from Tellynest, and what that's enough for.
  - **Live TV provider** is for admins. It reads one channel for 40 seconds and says if it's steady, comes in bursts or stops, and if its sound is broken. It uses one of your TV connections while it runs, and waits its turn if they're needed for something else.
- The Apple TV app needs building again from `appletv/` to get it.

## 0.76.0 (beta), 1 January 2027

Changes since 0.75.7:

**Fixed**

- Live channels could stop and start again, mostly just after you picked one. Some providers send the first half minute at once, and Tellynest cut the viewer off for falling behind.
- On the Apple TV, films and shows could stop and start, drop to a lower quality or freeze when the connection was fine.

**Discover and requests**

- Discover has a search for any film or series. Each one shows its full cast with photos, its scores and reviews.
- Discover fills itself in once a day with your own free TMDB key. It no longer needs a script on the server.
- People in the family can ask for films and series. You choose who may ask and how often, and say yes or no in Settings > Requests. It goes straight to Radarr or Sonarr, so Seerr isn't needed.

**Sport**

- League and team logos on My Sports, if you've added a TheSportsDB key and ticked photos and logos.
- Pick your teams to get a reminder 15 minutes before a match. You can have every match in the TV guide recorded, and give a recorded match its own picture.

**Live TV**

- Recently watched channels have a row on Home.
- A list of free TV guides to pick from, by country.
- Channels can take the numbers they have on Sky Q in the UK. It shows what would change first, and there's an Undo.

**Accounts and settings**

- Forgotten usernames and passwords: set up an email account in Settings > Recovery, and the sign-in page can send a link. `docker exec -it tellynest python3 -m tellynest.rescue` gets you back in when you're locked out.
- Settings has its own menu, a search, and one page, Connections, for every other app.

**Smaller things**

- Rows for awards season, Valentine's, Mother's Day and Bonfire Night.
- A Scan for new button on Films and TV Shows.
- UK age ratings are kept where there is one, so children's profiles go by those.
- Movie night starts under More in the side menu. If you've arranged your own menu, it stays how you left it.
- The Apple TV app has recently watched channels, the new Discover pages and search, and team logos. Build it again from `appletv/` to get them.

## 0.75.7 (beta), 24 December 2026

Changes since 0.75.6:

- In Live TV, sections made of event channels (DAZN, PPV) are in channel number order, and open at the first event that's on or coming up. Before, they were sorted by what was on, so the numbers looked jumbled.
- In the dark theme, the bar with the times at the top of the TV guide is solid. Before, the channels underneath showed through it when you scrolled.

## 0.75.6 (beta), 24 December 2026

Changes since 0.75.4:

- The next episode is offered when the credits start on many more shows. Before, that often waited until the last 20 seconds. When the credits can't be found from the sound, Tellynest goes by the file's chapters, the rest of the season or the rest of the show, and otherwise offers it 30 seconds before the end.
- Skip credits works for films. It needs Plex's database connected (read-only, the same one used to bring over your watch history), or a film with its own credits chapter. If there's a scene after the credits, it takes you to that instead of the end.
- The Apple TV player has the same buttons as the website: back, play, forward and next episode, with everything else under Subtitles and Settings. It also uses the sound choice you saved on the website.
- The Apple TV app shows its update number at the bottom of the Account page.

## 0.75.4 (beta), 23 December 2026

Fixes since 0.75.2:

- Settings, Devices opens when Tellynest is started from a home screen icon. Before, it showed an error, so you couldn't sign a TV in there.
- The Dashboard no longer shows "sports: FileNotFoundError" when you don't have a sports folder. The same goes for any other media folder you've never had. It still warns you if a folder you use goes missing.
- The Apple TV app has My Sports and Box sets with their own pictures, and its code screen tells you the right place to type the code.

## 0.75.2 (beta), 23 December 2026

Changes from the first round of testing, since 0.72.0:

- The side menu can be put in your own order: press Organise menu, drag things where you want them (below More hides them), then Done. Each person has their own.
- A Back button on films, shows and lists that returns you to the same place on the page.
- New player controls: icons for play, skip and sound, with lists for Subtitles and Settings.
- Film series are now called Box sets, and TV Shows no longer has a Collections tab.
- My Sports has a new look, with what's on now and coming up, and suggestions of leagues to follow.
- In Discover, a title you already have opens straight away. "New to stream or buy" is now Latest releases.
- "Something's wrong" is now Report an issue.
- Home and My Sports open much faster, and box sets and big banner pictures are smaller to download.
- A clearer page when the server can't be reached.

## 0.72.0 (beta)

The first version for people to try, with ready-made images.

- Posters, descriptions, casts and episode names without Radarr or Sonarr, with your own free TMDB key.
- A `poster.jpg` in a film's own folder is used, with no key.
- The film player keeps its buttons in one row on a laptop.
- Images for x86-64 and 64-bit ARM.

## 0.71.2

Added since 0.61.4:

- Quick setup or Full setup, a list of what's left to do, and technical settings hidden until you ask for them.
- Pack for a trip: smaller copies of the next episodes, chosen by how many hours you need.
- People pages with someone's whole list of films and shows (needs your own TMDB key).
- Trailers before films, off at first.
- Subtitles from Bazarr, with sound and subtitle buttons in the player.
- Country lists, DAZN and pay-per-view sections in Live TV, and an import from Tunerkit with an undo.
- BBC, ITV and other free channels count when looking for a game, and HDHomeRun channel names match the guide.
- Settings > Connected Devices, Reports with library health in it, and picture cards for what's being watched.
- 4K away from home, if you choose it.
- Each person can ask for their own Plex history to be brought over.
- HDHomeRun tested with a real box and aerial. Freeview names match the guide when only the spaces differ (5USA and 5 USA), and Channel 5 is found too.
- A closed live channel gives its connection back after about 5 seconds.

## 0.61.4

Not released.

Added since 0.53.0:

- Live TV is built in: your IPTV login or playlist and its guide, set up in Settings, with one shared connection per channel. No separate tuner needed.
- My sports: each person follows their own leagues and teams, and sees only those. 47 popular leagues are built in.
- Connect Sportarr (optional): leagues, teams, badges, coming games, and its IPTV provider.
- No TheSportsDB key, photos or club badges are included. Add your own key in Settings > Sports data for coming games; photos are a separate switch, off at first. Leagues show coloured initials unless your own Sportarr has badges.
- A sports calendar, Where to watch with channel testing, a Sports only button in Live TV, and moving to the next channel when one fails.
- A sports folder for each person, a Keep button, and sport recordings that clear themselves away.
- Recordings are shared when two people record the same programme, and stay visible without live TV.
- The Apple TV app has My sports, coming games, Where to watch, Sports only, and moves to the next channel when one fails. It needs building in Xcode.
- Search across every channel for a game, a Sports page with pictures, and a "Show me around" tour.
- IPTV logins no longer appear in the log.
- A plain message when a folder can't be written to, instead of a database error.

## 0.53.0

Added since 0.31.0:

- First-run setup in the browser: a one-time setup code from the server's log, your admin account, which folder is films or TV (any names), then Radarr and Sonarr if you have them. The setup is gone once there's an account.
- Radarr and Sonarr connected from inside Tellynest (Settings > Radarr & Sonarr), with a Test button. They give posters, descriptions and episode names, download progress badges, and "Find a new copy". Keys are kept in config/arrs.json (mode 600) and never sent back to the browser.
- Library folders can have any name.
- Screen time for children's profiles: daily limits for weekdays and weekends, a bedtime, a warning 5 minutes before, and half an hour more with the account's PIN. It's counted and stopped on the server, Chromecast and AirPlay included.
- Movie night: everyone votes yes or no on their own phone. It only offers films that everyone there is allowed to watch.
- Live sport from the TV guide (Sports page and a home row), with Watch live and Record.
- "Something's wrong" reports, with a file check and Settings > Reports.
- Download progress on posters, and a bell for "Ready to watch".
- Profiles with age limits and PINs, Chromecast, AirPlay, a My profile page, seasonal rows, a redesigned Settings and Appearance.

## 0.31.0


Added since 0.27.0:

- Sports: a library for Sportarr's folder. Each league opens like a show, with a year for each season and each event as an episode, plus Sportarr's poster, event pictures and descriptions.
- Seasons as poster cards on show pages, and a picture for each episode (from the pictures Sonarr knows about).
- A Calendar: a month at a time, with new episodes of your shows, films in cinemas, films out to stream or buy, and new series. Click a day for everything on it.
- The date of the next episode or new season on show pages.
- Badges on posters: New, New episode, Watched, 4K, Dolby Vision or HDR, and the score.
- IMDb, Rotten Tomatoes, Metacritic and TMDB scores on film pages, and your own reviews with stars.
- A Mark watched button next to Play, on the website and the Apple TV.
- Each person can reorder or hide items in the side menu. The Apple TV follows.
- Admins can change a poster. The nightly job leaves it alone.
- Live TV keeps HDR on an Apple TV for channels that send it.

- Films, TV shows and live TV in one place, in a browser or on an Apple TV.
- Plays the file as it is when the device can, and converts it on the fly when it can't (NVIDIA or CPU). 4K HDR and surround on the Apple TV.
- Live TV from an M3U playlist with an XMLTV guide, with recording and series recording.
- Accounts with their own libraries, watch history, watchlist and screen limits. Invites by link.
- Continue watching with Mark watched and Remove.
- Discover: new films and series from TMDB, with requests sent to Seerr.
- Brings over watch history from Plex.
- Watching away from home through an entrance that only lets in what it should.
