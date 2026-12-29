# Remote Access & Google Play Store Deployment Guide

## 1. Host the System Remotely Over HTTPS
Your portals currently run locally on `127.0.0.1`. For teachers and students to access them from anywhere — and for Google Play Store packaging — host the app on a public **HTTPS** domain (for example `https://app.your-school-domain.com`).

### Required environment variables in production
- `SECRET_KEY` — a long random string (keeps sessions valid across restarts).
- `COOKIE_SECURE=1` — enforces HTTPS-only session cookies.
- `ANDROID_PACKAGE_NAME` — your Android package ID (default: `ug.emps.mobileapp`).
- `ANDROID_SHA256_FINGERPRINT` — SHA-256 fingerprint from **Google Play Console → App integrity → App signing**.

### Running with a production server
- **Linux VPS:** `gunicorn -w 2 -b 0.0.0.0:5006 app:app` (put Nginx or Caddy in front for free SSL/HTTPS).
- **Windows Server:** `waitress-serve --host=0.0.0.0 --port=5006 app:app` (put Caddy or Cloudflare Tunnel in front for HTTPS).

---

## 2. Package the Mobile App for Google Play Store (`.aab`)
`6-mobile-app` is already configured as an installable **PWA** with:
- `/static/manifest.json`
- `/sw.js` (service worker)
- `/static/logo.png`
- `/.well-known/assetlinks.json` (Digital Asset Links for full-screen Android TWA)

### Option A — Easiest (No local Android SDK needed)
1. Deploy `6-mobile-app` to your public HTTPS URL (e.g. `https://app.your-school-domain.com`).
2. Go to **https://www.pwabuilder.com/** and enter your live HTTPS URL.
3. Click **Package for stores → Android → Generate Package**.
4. Download the signed **`.aab`** (Android App Bundle) and note the **SHA-256 fingerprint**.
5. Set `ANDROID_SHA256_FINGERPRINT` on your server so `/.well-known/assetlinks.json` returns the matching key (this removes the browser address bar inside the app).

### Option B — Bubblewrap CLI (Google's official tool)
Requires Node.js, JDK 17+, and Android SDK:
```bash
npm i -g @bubblewrap/cli
bubblewrap init --manifest https://app.your-school-domain.com/static/manifest.json
bubblewrap build
```
This outputs `app-release-bundle.aab`.

---

## 3. Publish on Google Play Console
1. Register a **Google Play Developer account** (\$25 one-time fee) at https://play.google.com/console.
2. Create a new app: **English Medium Nursery & Primary School**.
3. Upload your **`.aab`** bundle under **Testing → Internal testing** (or **Production**).
4. Fill in the Store listing (app icon `logo.png`, screenshots, privacy policy URL, and content rating).
5. Copy the **App signing key certificate SHA-256** from Play Console into your server's `ANDROID_SHA256_FINGERPRINT` environment variable.
6. Submit for Google Play review. Once approved, staff and students can download it directly from Google Play.
