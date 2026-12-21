# Deploying BankFlow Intelligence

The project ships with a **processed development sample** (3,000 randomly chosen applications, about 6 MB in
`data/sample/`), so the dashboard works immediately after unzipping or cloning, with no data download. The full
dataset (31,509 applications) is built locally from the raw log and is not committed by default.

| Option | Data shown | Memory needed | Best for |
|---|---|---|---|
| A. Run locally | Sample, or full after running the pipeline | ~0.45 GB (sample) · ~1.5 GB (full) | Development, presenting from your laptop |
| B. Streamlit Community Cloud | Sample | ~0.45 GB | A free public link for a demo or class |
| C. Docker on a server | Sample, or full (mounted or baked in) | ≥ 2 GB for full data | A permanent deployment with the full dataset |

Measured on this project: the sample server peaks at about 0.43 GB after every page has been used, including the
simulation and model training, and stays there (about 0.42 GB after 90 different filter combinations). Most of it
is the libraries themselves (pandas, scikit-learn, PM4Py). A pass over all full-data analyses peaked at about 1.4 GB.

Memory is kept bounded on purpose: cached results expire after an hour and only a few are kept per analysis
(`CACHE_TTL` in `src/ui.py`), text columns are stored in compact Arrow format, model training runs in a single
process (`n_jobs=1`; parallel workers would each copy the data), and every page hands freed memory back to the
operating system when it finishes.

Every page labels the sample clearly ("Development sample: results are NOT final findings"). The final findings are
in `reports/`, computed on the full dataset.

---

## A. Run locally

Requires Python 3.11.

```bash
cd BankFlow-Intelligence
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run Home.py          # opens http://localhost:8501 with the sample
```
On Windows, use `py -3.11 -m venv .venv`, then `.venv\Scripts\pip` and `.venv\Scripts\streamlit`.

To add the **full dataset**, download `BPI Challenge 2017.xes.gz` from
https://data.4tu.nl/articles/dataset/BPI_Challenge_2017/12696884 and save it as
`data/raw/BPI_Challenge_2017.xes.gz`. Then run:

```bash
.venv/bin/python -m src.pipeline --sample 3000   # ~1 min; checks the MD5, writes data/processed and data/sample
```
After that, the sidebar's **Dataset** selector offers both "Full dataset" and "Development sample".

## B. Streamlit Community Cloud (free public link)

1. Create a GitHub repository and push the `BankFlow-Intelligence` folder as its root. The `.gitignore`
   already keeps out the virtual environment, the raw log and the full processed tables, and keeps in the sample.
   ```bash
   cd BankFlow-Intelligence
   git init && git add . && git commit -m "BankFlow Intelligence"
   git branch -M main
   git remote add origin https://github.com/<your-account>/bankflow-intelligence.git
   git push -u origin main
   ```
2. Go to https://share.streamlit.io, sign in with GitHub, and choose **Create app → Deploy a public app from GitHub**.
3. Choose the repository and branch `main`, and set the **main file path** to `Home.py`.
4. Under **Advanced settings**, choose **Python 3.11**. No secrets are needed.
5. Click **Deploy**. The first build installs the requirements and takes a few minutes. You then get a public
   `*.streamlit.app` URL.

Updates: push to `main` and the app redeploys automatically.

**Live deployment:** https://bankflow-intelligence.streamlit.app (repository `BOOGEYMAN0806/bankflow-intelligence`,
branch `main`, main file `Home.py`, Python 3.11). Each commit to `main` redeploys it automatically.
If the app ever shows "This app has gone over its resource limits", open it while signed in, click **Manage app**
(bottom right) → **⋮** → **Reboot app**.

**Full data on Community Cloud is not recommended.** The full tables (about 57 MB) fit in GitHub, but the analyses
peak at about 1.4 GB of memory, which is above what the free tier reliably provides. Use option C for the full dataset.

## C. Docker (any server or cloud VM)

The included `Dockerfile` builds a self-contained image (Python 3.11, non-root user, health check on
`/_stcore/health`).

```bash
cd BankFlow-Intelligence
docker build -t bankflow .
docker run -d --name bankflow -p 8501:8501 --restart unless-stopped bankflow
```
Open `http://<server-address>:8501`.

> The image definition was checked against the pinned requirements (every package has Linux wheels for
> x86-64 and ARM64), but it was not built on the development machine, which has no Docker installed.
> Run the build once on your server and check `docker logs bankflow` before sharing the link.

**Full dataset with Docker.** Either:
- **Mount it at run time** (recommended, so the data isn't built into the image): run the pipeline on the host as
  in option A, then
  ```bash
  docker run -d --name bankflow -p 8501:8501 --memory 3g -v "$PWD/data:/app/data:ro" bankflow
  ```
- **Bake it into the image:** run the pipeline before `docker build`. `data/processed/` is then copied into the
  image (the raw log is excluded by `.dockerignore`).

Give the container at least 2 GB of RAM for the full dataset.

Typical hosts: a small VM (2 vCPU / 4 GB) on any cloud provider, or a container service such as Google Cloud Run,
Azure Container Apps, AWS App Runner, Render or Railway. Configure the service to listen on port 8501 and set its
memory to 2–4 GB.

### Putting it behind HTTPS
For a public server, put a reverse proxy such as Caddy or Nginx in front of port 8501 and terminate TLS there.
Streamlit uses WebSockets, so the proxy must forward `Upgrade`/`Connection` headers. Caddy does this by default:
```
bankflow.example.com {
    reverse_proxy localhost:8501
}
```

## Checking a deployment

Before sharing a link, run the same checks that were used to sign off this build:

```bash
python -m pytest                              # 76 tests: analytics, edge cases and every page on the sample
python -m tests.ui_harness --dataset sample   # every page x 9 filter scenarios x every control (~2 min)
python -m tests.ui_harness --dataset full     # the same on the full dataset, if data/processed exists (~15 min)
```

Both harness runs must end with `0 failing page runs`. Then open the URL and click through the nine pages.
Versions are pinned in `requirements.txt` (Streamlit 1.43.2, PM4Py 2.7.15.3, pandas 2.2.3). Do not loosen
the pins without rerunning these checks.

## Notes and limits

- **Licence:** the dataset is published by 4TU.ResearchData under the 4TU General Terms of Use. The dashboard
  shows the citation on every page. Keep it if you redeploy.
- **No authentication:** anyone with the URL can view the dashboard. For a private deployment, use a private
  Community Cloud app (viewers must be invited) or put the Docker deployment behind your organisation's single sign-on.
- **Reports are not regenerated by the web app.** The PDF report and slide deck are produced offline with
  `python -m src.deliverables` on the full dataset.
- **Troubleshooting:** "No processed data found" means `data/sample/` or `data/processed/` is empty; run the
  pipeline, or restore the sample files from the zip or repository.
