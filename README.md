# Tellynest

Your own films, TV shows and live TV in one place, on a browser, a phone or an Apple TV. It's like Plex, but it runs entirely in your house, with no account anywhere else and nothing phoning home.

> **Not released yet.** This is the code as it runs at home. It works, but there are no ready-made images and no installer yet. Expect rough edges.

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
- **Apple TV app** in `appletv/`, built with Xcode.

## Getting started

You need Docker and your media in folders like these:

```
media/movies/Film Name (2024)/Film Name (2024).mkv
media/tv/Show Name (2021)/Season 01/Show Name (2021) - S01E01 - Title.mkv
```

`{tmdb-123}` or `{tvdb-123}` in a folder name helps it find the right details. For 4K copies there are `movie4k` and `tv4k` folders as well.

1. Build the image: `docker build -t tellynest:latest .`
2. Edit `compose.yaml`: point `/media` at your media and set `user:` to whoever owns the folders.
3. Start it: `docker compose up -d`
4. Make the first account. There's no set-up page, so nobody else on your network can claim it:
   `echo -n 'your-password' | docker exec -i tellynest python3 -m tellynest.auth yourname admin`
5. Open `http://<server>:8799` and sign in.

Live TV, users, quality and backups are all in **Settings** (the spanner).

## Extras that run on the server

The scripts in `tools/` run on the server itself, not in the container, so their keys never go into Tellynest:

- `discover.py`: makes the Discover lists from TMDB once a day. Needs a TMDB key in `/root/.config/tmdb-token`.
- `seerr_requests.py`: hands Discover requests to Seerr. Run it every minute from cron.
- `import_metadata.py`: copies descriptions, posters, scores and episode pictures from Radarr and Sonarr, and leagues and events from Sportarr. It also lists upcoming episodes for the Calendar.

All three are optional.

## Watching away from home

Keep port 8799 on your home network. For watching away, put a reverse proxy in front that adds the header `X-Tellynest-Outside: 1` to every request from outside, and list the proxy in `FORWARDED_ALLOW_IPS`. Visitors with that header:

- can never use admin pages, whatever their account says
- get 1080p at most
- are locked out after a few wrong passwords

## Apple TV

Open `appletv/MediaBuildPlayer.xcodeproj` in Xcode. Change `playerAddress` at the top of `App.swift` to your server, pick your own team and bundle ID, and run it on the Apple TV. With a free Apple account the app needs re-signing every 7 days.

## Tests

`tools/test.sh` runs about 80 tests in a throwaway container (no media or GPU needed).

## Licence

AGPL-3.0-or-later. If you change it and let other people use it, you share your changes with them.

Built with help from Claude (Anthropic).
