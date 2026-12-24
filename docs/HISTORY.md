## Changelog

### 0.4 (2026-12-24)

- `SignedCookieManager` now logs a warning when it is created without
  expiration (`TTL` set to `0` or `None`).
- The documentation is now written in Markdown.

### 0.3 (2026-12-24)

- Dropped support for Python 3.10 and older. Python 3.11 or newer is required.
- small fixes : added time zone on expiration.

### 0.2 (2021-11-08)

- Invalid time signature now trigger the generation of a new cookie.

### 0.1 (2021-11-08)

- Fork-evolution from `cromlech.session`
