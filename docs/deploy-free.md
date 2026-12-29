# How the demo is hosted for free

| Part | Where | Reads |
|---|---|---|
| API | [Vercel](https://credit-risk-analyzer-seven.vercel.app/docs), Hobby plan | `vercel.json`, and the package list in `pyproject.toml` |
| Page | [Streamlit Community Cloud](https://credit-risk-analyzer-loan.streamlit.app/) | `app/main.py` and `app/requirements.txt` |

Both are linked to the GitHub repo and update themselves on every push to `main`. Neither uses the Docker images. GitHub Actions builds and tests those.

## Set it up again

1. **API:** on [vercel.com/new](https://vercel.com/new), import the repo and deploy it without changing any setting. Open `/health` on the new address. It should say `"status":"ok"`.
2. **Page:** if the API's address changed, put the new one in `LIVE_API` in `app/main.py`. On [share.streamlit.io](https://share.streamlit.io), create an app from the repo with branch `main`, file `app/main.py` and Python 3.12.
3. **Sharing:** an app from a private repo starts out private. Make it public under **Settings > Sharing**.

## Good to know

- **Sleep:** the page sleeps after 12 hours without visitors, and the next visitor has to wake it. The API needs a few extra seconds on its first request after a quiet spell.
- **Size:** the API took 297 MB when it was deployed. Vercel's limit for Python is 500 MB.
- **Versions:** both package lists must match `requirements.lock`. `tests/test_hosting.py` checks this.
- **Privacy:** the API is public and has no login. It does not store or log applications. Enter invented applicants only.
- **Limits:** free plans can change. See [Vercel's limits](https://vercel.com/docs/functions/limitations) and [Streamlit's limits](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app).
