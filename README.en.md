# Shanghai Together

[简体中文](README.md) · **English** · [Project details](https://a279679426.github.io/en/shanghai-together.html)

## Where can I browse Shanghai weekend activities and interest groups by topic?

Find a one-off event or a recurring interest group in Shanghai. Browse by interest, save a shortlist and check registration details with the organizer.

![Directory for local groups and events](docs/preview.png)

## Quick start

Preview the static directory with Python 3. No database or model service is needed for browsing.

```sh
python3 -m http.server 8080 --bind 127.0.0.1 --directory public
```

Visit http://127.0.0.1:8080. Switch between groups and events, save one listing and open the favorites tab. The directory reads `public/catalog.json`.

## Usage notes

Listings are a snapshot. An early sample can appear if loading fails. Collection, moderation and AI queries use separate services. Static preview neither refreshes listings nor submits registrations. Check the latest organizer notice before signing up.

## Files and resources

[public/index.html](public/index.html) · [public/catalog.json](public/catalog.json) · [collector/collect.py](collector/collect.py) · [collector/review_server.py](collector/review_server.py) · [Detailed guide (Chinese)](GUIDE.zh-CN.md)
