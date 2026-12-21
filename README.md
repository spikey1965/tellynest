# Tellynest

Your own films, TV shows and live TV in one place, on a browser, a phone or an Apple TV. It's like Plex, but it runs entirely in your house, with no account anywhere else and nothing phoning home.

> **Not released yet.** This is the code as it runs at home. It works, but there are no ready-made images yet, so you build it yourself (one command). Expect rough edges.

## What it does

- **Films and TV shows** from your own folders, with posters, descriptions, cast, reviews and similar titles.
- **Plays anything.** It sends the file as it is when the device can play it, and converts it on the fly when it can't. An NVIDIA card makes this quick; without one it uses the processor.
- **4K HDR and surround** on the Apple TV. Phones and browsers get 1080p and stereo, which is what they can play.
- **Automatic quality** that drops down when the connection is slow, with a choice of 1080p, 720p and 480p.
- **Live TV and a TV guide** from an M3U playlist and an XMLTV guide, including a picture-in-the-corner guide. You can record a programme or a whole series.
- **Accounts for the family**, each with their own libraries, watch history, watchlist and number of screens. You invite people with a link.
- **Continue watching**, with Mark watched and Remove, and a Mark watched button next to Play.
- **Seasons and episodes with pictures**: a poster card for each season and a picture for each episode.
- **Calendar**: a month at a time with new episodes of your shows, films in cinemas or out to stream, and new series. Click a day to see everything on it.
- **Badges and scores**: New, 4K, Dolby Vision or HDR on posters; IMDb, Rotten Tomatoes, Metacritic and TMDB scores; your own reviews with stars.
- **Sports** from Sportarr: each league opens like a show, each event like an episode.
- **Discover**: new films and series, with an "In library" tag and a Request button that sends things to Seerr.
- **Brings over your Plex watch history** (read-only; Plex is not changed).
- **Watching away from home**, through a small entrance that only lets in what it should (see below).
- **Profiles for the family** inside one account, with age limits, a PIN, and **screen time** for children: a daily limit for weekdays and another for weekends, plus a bedtime. It's counted on the server across every screen. A grown-up's PIN adds half an hour.
- **Movie night**: pick who's watching, everyone says yes or no to films on their own phone, and it shows the ones you all said yes to.
- **Download progress** on posters, and a bell when something you asked for is ready.
- **"Something's wrong"** on any film or episode. You can check the file, or have Radarr or Sonarr fetch a new copy.
- **Live sport from the TV guide**, with Watch live and Record.
- **Chromecast** (Chrome on Android and computers) and **AirPlay** (Safari on iPhone and iPad).
- **Apple TV app** in `appletv/`, built with Xcode.

## Getting started

You need Docker, and your media in folders laid out the way Radarr and Sonarr do it: a folder for films with one folder per film, and a folder for TV with one folder per show.

```
media/Movies/Film Name (2024)/Film Name (2024).mkv
media/TV Shows/Show Name (2021)/Season 01/Show Name (2021) - S01E01 - Title.mkv
```

The folder names don't matter: the setup asks which is which. `{tmdb-123}` or `{tvdb-123}` in a folder name helps it find the right details.

1. Build the image: `docker build -t tellynest:latest .`
2. Edit `compose.yaml`: point `/media` at the folder that holds your films and TV folders, and set `user:` to whoever owns `./config`.
3. Start it: `docker compose up -d`
4. Get the setup code: `docker logs tellynest` shows a line with "setup code". Only someone who can see the server's log can set it up, so nobody else on your network can claim it.
5. Open `http://<server>:8799`. The setup takes about a minute:
   - **Your account**: the setup code, then your username and password. You're the admin.
   - **Media folders**: it looks in `/media` and suggests which folder is films, TV, and 4K. Change anything it got wrong.
   - **Radarr and Sonarr** (optional): their address and API key. With these you get posters and descriptions, "Downloading 45%" badges, and "Something's wrong" can fetch a new copy. You can add them later in **Settings > Radarr & Sonarr**.
   - **Done.** Films and shows appear as it finds them.

On a test machine it took 8 seconds from `docker compose up` to a film playing, not counting the typing. The setup only appears while there are no accounts. Once you've made yours, it's gone.

Live TV, users, quality and backups are all in **Settings**.

## Extras that run on the server

Radarr and Sonarr are handled inside Tellynest once you've connected them. Their API keys are kept in `config/arrs.json`, readable only by Tellynest. They aren't in backups and are never sent back to the browser.

A few optional scripts in `tools/` run on the server itself, not in the container:

- `discover.py`: makes the Discover lists and Calendar from TMDB once a day. Needs a TMDB key in `/root/.config/tmdb-token`.
- `seerr_requests.py`: hands Discover requests to Seerr. Run it every minute from cron.
- `import_metadata.py`: reads Radarr's and Sonarr's own databases for more than their API gives: cast, critics' reviews, similar titles, episode pictures, and Sportarr's leagues and events. If you use it, create an empty file `config/host-jobs`. Tellynest then leaves Radarr and Sonarr to your server's jobs, so the two never do the same work twice.

## Watching away from home

Keep port 8799 on your home network. For watching away, put a reverse proxy in front that adds the header `X-Tellynest-Outside: 1` to every request from outside, and list the proxy in `FORWARDED_ALLOW_IPS`. Visitors with that header:

- can never use admin pages, whatever their account says
- get 1080p at most
- are locked out after a few wrong passwords

## Apple TV

Open `appletv/MediaBuildPlayer.xcodeproj` in Xcode. Change `playerAddress` at the top of `App.swift` to your server, pick your own team and bundle ID, and run it on the Apple TV. With a free Apple account the app needs re-signing every 7 days.

## Tests

`tools/test.sh` runs about 130 tests in a throwaway container (no media or GPU needed).

## Licence

AGPL-3.0-or-later. If you change it and let other people use it, you share your changes with them.

Built with help from Claude (Anthropic).
