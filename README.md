# Tellynest

Your own films, TV shows and live TV in one place, on a browser, a phone or an Apple TV. It's like Plex, but it runs in your house, needs no account anywhere else, and sends no usage data to anyone.

> **This is a beta.** My family uses it every day, but other homes will find things we haven't. Please [report a problem](https://github.com/spikey1965/tellynest/issues/new/choose) when something goes wrong, and keep your current media server until you trust this one. Tellynest only ever reads your films and shows.

![A film's page, with Play, Pack for a trip and Report an issue](docs/film.jpg)

| | |
|---|---|
| ![The TV guide](docs/guide.jpg) **Live TV and guide** | ![Channel numbers, switches and guides](docs/channels.jpg) **Your channels, your way** |
| ![Record or Record series](docs/record.jpg) **Record one or the series** | ![Choosing teams to follow](docs/teams.jpg) **Follow your local team** |
| ![Daily limits and a bedtime](docs/screen-time.jpg) **Screen time for children** | ![Yes or No on a film](docs/movie-night.jpg) **Movie night** |
| ![Dragging Live TV up the side menu](docs/organise.jpg) **Put the menu in your order** | ![The player, with its buttons along the bottom](docs/player.jpg) **Simple player controls** |

<details><summary>More pictures</summary>

![Home page](docs/home.jpg)
![My Sports, with suggestions of leagues to follow](docs/sports.jpg)
![Quick setup or Full setup](docs/setup.jpg)
![Pack for a trip](docs/pack.jpg)
![Problems people reported](docs/reports.jpg)

</details>

The films are Blender's free ones and the family is made up. The guide and channel list show UK Freeview from an HDHomeRun on an aerial; Tellynest comes with no channels. Channel names and logos belong to their owners.

## What it does

- **Films and TV shows** from your own folders, with posters, descriptions, cast, reviews and similar titles.
- **Plays anything.** It sends the file as it is when the device can play it, and converts it on the fly when it can't. An NVIDIA card makes this quick; without one it uses the processor.
- **4K HDR and surround** on the Apple TV. Phones and browsers get 1080p and stereo, which is what they can play.
- **Automatic quality** that drops down when the connection is slow, with a choice of 1080p, 720p and 480p.
- **Live TV and a TV guide** from an M3U playlist or an Xtream login you have the right to use, with an XMLTV guide you add, including a picture-in-the-corner guide. You can record a programme or a whole series. It works with an **HDHomeRun** and an aerial: add `http://HDHOMERUN-IP/lineup.m3u` as an M3U source. Tested with a CONNECT DUO on UK Freeview, where channels keep the box's own numbers. No live TV? Then it simply doesn't show.
- **Channels your way**: switch them on or off, renumber them, and change the guide on any channel.
- **Pack for a trip**: say how many hours you need, and it makes smaller copies of the next episodes to download.
- **People pages**: press an actor or director to see what else they've made. Needs your own free TMDB key.
- **Subtitles from Bazarr**, if you run it, and a list of what's missing them.
- **Check my connection**: how fast a phone, computer or Apple TV is connected to Tellynest and what that's enough for, and for admins, whether a live channel arrives steadily from your provider. It doesn't use an outside speed test.
- **Connected Devices**: see what's signed in, rename it, or sign it out.
- **Accounts for the family**, each with their own libraries, watch history, watchlist and number of screens. You invite people with a link.
- **Forgotten passwords**: with an email account set up, people get a link to choose a new one. There's a command for when you're locked out yourself (see below).
- **Recently watched channels** on Home, if you use live TV.
- **Continue watching**, with Mark watched and Remove, and a Mark watched button next to Play.
- **Seasons and episodes with pictures**: a poster card for each season and a picture for each episode.
- **Calendar**: a month at a time with new episodes of your shows, films in cinemas or out to stream, and new series. Click a day to see everything on it.
- **Your own menu**: press Organise menu, drag things into place, then Done. Anything you hide goes under More.
- **Box sets**: films that belong together, each set with its own page.
- **Badges and scores**: New, 4K, Dolby Vision or HDR on posters; IMDb, Rotten Tomatoes, Metacritic and TMDB scores; your own reviews with stars.
- **Sports** from Sportarr: each league opens like a show, each event like an episode.
- **Discover**: new films and series, a search for anything else, and the full cast, scores and reviews. Needs your own free TMDB key.
- **Requests**: people in the family can ask for a film or series. You choose who may ask, and it goes to your Radarr or Sonarr once you say yes.
- **Brings over your Plex watch history** (read-only; Plex is not changed).
- **Skip Intro and Skip credits**, and the next episode offered when the credits start. For films, Skip credits comes from Plex's database or the film's own chapters, and it never skips a scene after the credits.
- **Watching away from home**, through a small entrance that only lets in what it should (see below).
- **Profiles for the family** inside one account, with age limits, a PIN, and **screen time** for children: a daily limit for weekdays and another for weekends, plus a bedtime. It's counted on the server across every screen. A grown-up's PIN adds half an hour.
- **Movie night**: pick who's watching, everyone says yes or no to films on their own phone, and it shows the ones you all said yes to.
- **Download progress** on posters, and a bell when something you asked for is ready.
- **Report an issue** on any film or episode. You can check the file, or have Radarr or Sonarr fetch a new copy.
- **Live sport from the TV guide**, with Watch live and Record. Each person follows their own leagues and teams.
- **Sports calendar**: the coming games of the teams and leagues you follow (needs your own TheSportsDB key, or Sportarr; without either it shows what's in your TV guide).
- **Your teams**: pick them to get a reminder 15 minutes before a match, and have every match in the TV guide recorded if you like.
- **Where to watch**: every channel you have that's showing a game, tested to see which ones work. If the channel you're watching fails, it moves to the next.
- **A sports folder for each person** (100 GB), with a Keep button. Sport recordings nobody keeps are deleted after 30 days, which you can change.
- **Chromecast** (Chrome on Android and computers) and **AirPlay** (Safari on iPhone and iPad).
- **At home and away**: made for your home network, and it works away from home too once you've set that up (see below).
- **Phones and tablets**: use it in the browser, and add it to the home screen. iPhone, iPad and Android apps are being looked into.
- **Apple TV app** in `appletv/`, built with Xcode.

## Getting started

You need Docker, and your media in folders laid out the way Radarr and Sonarr do it: a folder for films with one folder per film, and a folder for TV with one folder per show.

```
media/Movies/Film Name (2024)/Film Name (2024).mkv
media/TV Shows/Show Name (2021)/Season 01/Show Name (2021) - S01E01 - Title.mkv
```

The folder names don't matter: the setup asks which is which. `{tmdb-123}` or `{tvdb-123}` in a folder name helps it find the right details.

1. Make a folder for it and get the compose file:
   ```bash
   mkdir tellynest && cd tellynest
   curl -fsSLO https://raw.githubusercontent.com/spikey1965/tellynest/main/compose.yaml
   ```
2. Make its folders and give them to the user it runs as: `mkdir -p config transcode recordings && sudo chown 1000:1000 config transcode recordings`. If you skip this, Docker makes them as root and Tellynest can't start.
3. Edit `compose.yaml`: change `/path/to/media` to the folder that holds your films and TV folders. If you want it to run as someone other than `1000:1000`, change `user:` and use the same numbers in step 2.
4. Start it: `docker compose up -d`. There are ready-made images for ordinary PCs and NAS boxes (x86-64) and for 64-bit ARM, such as a Raspberry Pi 4 or 5. A Pi can play files as they are, but it's too slow to convert video.
5. Get the setup code: `docker logs tellynest` shows a line with "setup code". Only someone who can see the server's log can set it up, so nobody else on your network can claim it.
6. Open `http://<server>:8799`, type the setup code, and make your account. You're the admin. Then choose:
   - **Quick setup**: check which folder is films and which is TV, and start watching.
   - **Full setup**: also connects Radarr, Sonarr and Sportarr, if you use them.

   Settings > Dashboard then lists what's left, such as live TV and inviting the family. You can do any of it later.

### Posters and descriptions

Setup asks for a TMDB key, which is free: make an account at [themoviedb.org](https://www.themoviedb.org), then go to Settings > API. Tellynest then finds posters, descriptions, casts and episode names from your folder names. You can skip it and add the key later in **Settings > Libraries**, which also lists anything it couldn't find.

- Name folders with the year, like `Sintel (2010)`. If it finds the wrong film, put TMDB's number at the end: `Sintel (2010) {tmdb-45745}`.
- A `poster.jpg` or `fanart.jpg` already in a film's or show's folder is used without a key.
- If you connect Radarr and Sonarr, their details are used first.

### Updating

```bash
docker compose pull && docker compose up -d
```

Your accounts, history and settings are in `config` and stay as they are. What's new is in the [changelog](CHANGELOG.md), and in **Settings** in the app. To be told about new versions, press **Watch > Custom > Releases** on GitHub.

### When something goes wrong

[Open an issue](https://github.com/spikey1965/tellynest/issues/new/choose) and say what you pressed, what happened and what you expected. `docker logs tellynest --tail 100` often shows why. **Take out passwords, your provider's address and the setup code before you paste anything**: issues are public.

The setup only appears while there are no accounts. Once you've made yours, it's gone.

**Locked out?** Run this on the server. It lists the usernames and sets a new password:

```bash
docker exec -it tellynest python3 -m tellynest.rescue
```

For everyone else, add an email account in **Settings > Recovery**. Gmail and iCloud need an app password, not your normal one. The sign-in page can then send people their username and a link for a new password.

Live TV, users, quality and backups are all in **Settings**.

## Live TV

In **Settings > Live TV & DVR**, open **Add a source** and type your provider's Xtream login or M3U address. An Xtream provider's TV guide comes with it. For M3U, add a guide under **Guides**: pick your country from the list of free ones, or type an address. Set how many connections your subscription allows, there and under **Recording**.

Channels arrive switched off, because providers often have thousands. Under **Channels > Groups**, turn on the ones you want. Everyone watching the same channel shares one connection.

Live sport is found by channel name, and for now that means UK channels: Sky Sports, TNT Sports, Premier Sports, Eurosport and a few more. BBC, ITV and other free channels count too, and so do DAZN and pay-per-view channels when the game is in the channel's name.

**HDHomeRun:** a box lists everything your aerial can see, and some of it won't play. Internet-only channels send no picture over the aerial, and some channels, like BBC Three and BBC Four, only broadcast in the evening. Set the number of streams to the number of tuners in the box.

Tellynest comes with no channels and no provider. You need your own subscription.

## Sportarr (optional)

[Sportarr](https://github.com/Sportarr/Sportarr) isn't needed: 47 popular leagues are built in, and sport shows up once you have live TV. If you do run it, type its address and API key once in **Settings > Sportarr**. That brings over all its leagues, teams, badges and coming games. **Bring it over** also copies the IPTV provider that's set up there, login and TV guide included. Tellynest only reads from Sportarr and never changes it.

## Coming games (optional)

The sports calendar can look up games weeks ahead from [TheSportsDB](https://www.thesportsdb.com). Tellynest comes with no key, so add your own in **Settings > Sports data**. Their free key is meant for developing and testing, so read [their terms](https://www.thesportsdb.com) to see which plan suits you.

Showing their photos is a separate switch, off at first. TheSportsDB doesn't say what licence its league, team and event photos have, so leave it off if anyone outside your home can see your server.

## What it contacts outside your house

There's no account, telemetry or update check. It does fetch these:

- your own IPTV provider and TV guide, if you add them
- TheSportsDB, only once you've added your own key
- YouTube, if you press a trailer that isn't on your server
- pictures from wherever your guide or Sportarr keep them, and TheSportsDB's if you switch them on. Your browser loads some of these itself.
- Google's Chromecast script, loaded by browsers that can cast
- TMDB, only once you've added your own key, or if you run the optional scripts below. Details, pictures, Discover's lists and its search come from there. The connection check in Settings also sees whether TMDB answers.
- EPGShare01 or epg.pw, if you pick one of the free TV guides in the list
- Sky's TV guide (`awk.epgsky.com`), only when you press the button for Sky Q channel numbers
- your own email account's mail server, if you set up Recovery
- your own Gotify, Library Doctor, Radarr, Sonarr and Sportarr, if you connect them

## Extras that run on the server

Radarr and Sonarr are handled inside Tellynest once you've connected them. Their API keys are kept in `config/arrs.json`, readable only by Tellynest. They aren't in backups and are never sent back to the browser.

A few optional scripts in `tools/` run on the server itself, not in the container:

- `discover.py`: makes the Discover lists and Calendar from TMDB once a day, on a server with `config/host-jobs` (below). Without that, Tellynest does it by itself. Needs a TMDB key in `/root/.config/tmdb-token`.
- `seerr_requests.py`: hands Discover requests to Seerr instead, also only with `config/host-jobs`. Run it every minute from cron.
- `import_metadata.py`: reads Radarr's and Sonarr's own databases for more than their API gives: cast, critics' reviews, similar titles, episode pictures, and Sportarr's leagues and events. If you use it, create an empty file `config/host-jobs`. Tellynest then leaves Radarr and Sonarr to your server's jobs, so the two never do the same work twice.

## Watching away from home

Keep port 8799 on your home network. For watching away, put a reverse proxy in front that adds the header `X-Tellynest-Outside: 1` to every request from outside, and list the proxy in `FORWARDED_ALLOW_IPS`. Visitors with that header:

- can never use admin pages, whatever their account says
- get 1080p at most, unless you choose 4K in Settings
- are locked out after a few wrong passwords

## Apple TV

Open `appletv/MediaBuildPlayer.xcodeproj` in Xcode. Adding leagues, invites and settings are done on the website.

Change `playerAddress` at the top of `App.swift` to your server, pick your own team and bundle ID, and run it on the Apple TV. With a free Apple account the app needs re-signing every 7 days.

## Tests

`tools/test.sh` runs more than 400 tests in a throwaway container (no media or GPU needed). Build the image first: `docker compose build`.

## Licence

AGPL-3.0-or-later. If you change it and let other people use it, you share your changes with them.

League and team names come from Sportarr and TheSportsDB. Names and logos belong to their owners; no logos are included. This product uses the TMDB API but is not endorsed or certified by TMDB.

Built with help from Claude (Anthropic).
