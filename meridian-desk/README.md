# Meridian — Market Intelligence Desk

Live news for major currencies, commodities, metals and top US stocks, plus a
macro/policy headline watch. Fetches server-side (Python) via Yahoo Finance
and RSS feeds — no browser CORS issues, no paid API key required.

## Deploy on Streamlit Community Cloud

Streamlit Cloud deploys **from a GitHub repository** — there's no direct
"upload a folder" option on Streamlit itself, so the repo is the delivery
mechanism.

### 1. Create a GitHub repo and upload these files
1. Go to [github.com/new](https://github.com/new), name the repo (e.g.
   `meridian-desk`), and click **Create repository**. Public or private
   both work with Streamlit Cloud.
2. On the new repo's page, click **Add file → Upload files**.
3. Drag in *everything in this folder*, including the hidden `.streamlit`
   folder and its `config.toml` (make sure your file browser shows hidden
   files, since they start with a dot — on Windows enable "Hidden items" in
   File Explorer's View tab; on Mac press `Cmd+Shift+.` in the Finder
   upload dialog).
4. Click **Commit changes**.

Your repo should end up with this structure:
```
meridian-desk/
├── .streamlit/
│   └── config.toml
├── .gitignore
├── meridian_desk.py
├── requirements.txt
└── README.md
```

### 2. Deploy on Streamlit Community Cloud
1. Go to [share.streamlit.io](https://share.streamlit.io) and sign in with
   GitHub.
2. Click **Create app** (or **New app**).
3. Pick your repo, branch (`main`), and set the main file path to
   `meridian_desk.py`.
4. Click **Deploy**.

### 3. (Optional) Enable AI sentiment tags
Without this step the app still works fully, using a transparent keyword
heuristic instead of Claude for sentiment.
1. On your deployed app's page, open the **⋮** menu → **Settings → Secrets**.
2. Add:
   ```toml
   ANTHROPIC_API_KEY = "your-key-here"
   ```
3. Save — the app restarts automatically and picks it up.

Never commit your API key into `meridian_desk.py` or any file in the repo;
always add it through the Secrets panel above.

## Run locally instead
```bash
pip install -r requirements.txt
streamlit run meridian_desk.py
```
