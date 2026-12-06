# YouTube Auto-Remixer (GitHub Actions + Google AI Studio + FFmpeg)

Automated hourly pipeline that discovers high-viewed Creative Commons (`CC BY`) YouTube topics and trending news headlines, pulls authorized/public-domain visual clips, generates title, description, tags, and category via **Google AI Studio (Gemini)**, remixes a vertical `9:16` Short with **FFmpeg**, and uploads it via **YouTube Data API v3** on **GitHub Actions** (so it runs even when your PC is turned off).

## Important Platform Limits

- **Daily Upload Quota:** YouTube Data API v3 grants 10,000 quota units/day by default, and `videos.insert` costs **1,600 units**. `MAX_UPLOADS_PER_DAY` defaults to `5` so hourly runs do not exhaust your quota.
- **Unverified OAuth Apps:** Newly created Google Cloud OAuth apps upload videos as **`private`** only until Google verifies the app (`PRIVACY_STATUS=private` by default). You can review and publish drafts in YouTube Studio, or submit your OAuth app for verification.
- **Authorized Clip Sources:** Standard YouTube watch URLs do not provide downloadable MP4s via the official API, and GitHub Actions IPs trigger anti-bot checks on third-party scrapers. This pipeline uses YouTube Data API v3 (`videoLicense=creativeCommon`) and Google News RSS for **topic & attribution discovery**, and sources **visual MP4 clips** from:
  1. Local `.mp4`/`.mov` files you add to `assets/clips/` (highest priority)
  2. **Pexels Video API** (when `PEXELS_API_KEY` is set)
  3. **NASA Image and Video Library** (public domain, no API key needed)

## 1. Local Setup (One-Time)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

1. **Google AI Studio API Key:** Create a key at https://aistudio.google.com/apikey (`GEMINI_API_KEY`).
2. **YouTube Data API v3 OAuth Credentials:**
   - In Google Cloud Console, enable **YouTube Data API v3**.
   - Create an **OAuth 2.0 Client ID** (Application type: **Desktop app**).
   - Copy `YOUTUBE_CLIENT_ID` and `YOUTUBE_CLIENT_SECRET`.
3. **Generate `YOUTUBE_REFRESH_TOKEN`:**
   ```powershell
   python scripts/get_youtube_refresh_token.py
   ```
   Sign in with the Google account that owns your YouTube channel (`@vridhi-pages`) and copy the printed `YOUTUBE_REFRESH_TOKEN`.

## 2. GitHub Actions Setup (Runs When Your PC Is Off)

1. Create a **private** GitHub repository and push this folder to `main`.
2. In GitHub **Settings → Secrets and variables → Actions → Secrets**, add:
   - `GEMINI_API_KEY`
   - `YOUTUBE_CLIENT_ID`
   - `YOUTUBE_CLIENT_SECRET`
   - `YOUTUBE_REFRESH_TOKEN`
   - `YOUTUBE_API_KEY` *(optional, for search)*
   - `PEXELS_API_KEY` *(optional, for stock video clips)*
   - `ZAPIER_WEBHOOK_URL` *(optional, to push uploaded Video ID & metadata to Google Sheets / Zapier)*
3. Optional **Repository Variables** (`Settings → Secrets and variables → Actions → Variables`):
   - `DISCOVERY_MODE`: `hybrid` (default), `youtube_cc`, or `news`
   - `NICHE_QUERY`: e.g. `science space AI technology`
   - `MAX_UPLOADS_PER_DAY`: `5`
   - `PRIVACY_STATUS`: `private`
4. Open the **Actions** tab, select **Hourly YouTube Auto-Remixer**, and click **Run workflow** to test immediately. Thereafter it runs every hour at `:00` UTC (`0 * * * *`) and commits `data/state.json` to avoid duplicate uploads.

## 3. Run Unit Tests Locally

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```
