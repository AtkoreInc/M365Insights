# Vendored front-end assets

The deployment server has no public internet access, so Bootstrap and Chart.js
are served from here rather than a CDN.

These files are **not** in the repository by default. Populate them once from a
machine with internet access:

```
python scripts/fetch_vendor.py
```

Expected files:

- `bootstrap.min.css`
- `bootstrap.bundle.min.js`
- `chart.umd.min.js`

If they are missing the portal still runs, but pages render unstyled and charts
do not appear. The Health page reports which files are absent.
