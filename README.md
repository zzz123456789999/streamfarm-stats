# Stream Farm live stats

Live page: views, followers and best clips for @streamfarmhq on TikTok, YouTube and Instagram.

- `scripts/pull.py` pulls TikTok + YouTube every 30 minutes (GitHub Actions, `.github/workflows/pull.yml`).
- Instagram and campaign money come from `data/manual.json`, updated from the laptop.
- `index.html` reads `data/stats.json` and reloads every 5 minutes.
