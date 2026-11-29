# Project ATOM website source edition

An open-source, static edition of the public [Project ATOM website](https://projectatom.ai/).
It includes editable HTML and CSS for 12 public routes. It is an independently
runnable extract, not the production monorepo or a deployment of Project ATOM's
online services. Its content was extracted from the late-November 2026 public
site revision and the CSS was adapted for a standalone server. Changes here do
not automatically change the live website.

## Run locally

Requires Python 3; no packages, secrets, build step, or database.

```sh
python3 -m http.server --bind 127.0.0.1 --directory site 8000
```

Visit <http://127.0.0.1:8000/>. Edit the appropriate `site/*/index.html` or
`site/site.css`. Serve the contents of `site/` at the domain root if hosting a fork.
Run the release tests with `python3 -B tests/check_release.py`.

## Scope and rights

The [MIT License](LICENSE) applies to the first-party website code (HTML
structure, stylesheet, and test code). Editorial copy embedded in HTML,
third-party works linked from the pages, and brand names and trademarks are
not relicensed by that notice. See [CONTENT-NOTICE.md](CONTENT-NOTICE.md).
Please change branding when hosting an independent fork.

This edition includes no Git history from the production repository, app
source or installers, integrations, service credentials, form processing,
donation and store operations, private APIs, accounts, admin tools, user
records, analytics, or binary assets. External links and out-of-scope pages
can still be visited as independent destinations.

## Video templates

See the [Project ATOM video template kit](video-templates/) for the Ask Anybody renderer and original logo artwork.
