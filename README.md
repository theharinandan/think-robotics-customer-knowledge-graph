# SUTRA: one clear record for every customer

Team Matrix, PS-01 "Customer Knowledge Graph", Think Robotics.

Upload company data in Excel. SUTRA joins the records that belong to one company, shows everything known about each customer, works out what they are building and which parts are missing, warns when they go quiet, and finds new companies to call. Every answer opens the record it came from.

**Watch first:** [docs/SUTRA_Demo.mp4](docs/SUTRA_Demo.mp4) is a three-minute demo with voice and captions.

**Read first:** [docs/SUTRA_Guide.pdf](docs/SUTRA_Guide.pdf) explains every algorithm, the test results, a five-minute demo and the limits.

**For questions:** [docs/SUTRA_Manual.pdf](docs/SUTRA_Manual.pdf) explains every screen: what each number means, the method behind it, why we chose it and why not another.

> The data that comes with SUTRA is synthetic. No accuracy has been measured on real company data.

## Run it

| How | Command |
|---|---|
| Windows | Double-click `run.bat` (64-bit Python 3.12, 3.13 or 3.14; no internet needed) |
| macOS or Linux | `./run.sh` |
| Docker with PostgreSQL | `cp .env.example .env`, edit it, then `docker compose up -d --build` |
| Vercel | See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) |

Open http://127.0.0.1:8000 and sign in as `manager@sutra.local`. `run.bat` sets the password `SutraDemo2026` for local use, unless you set `SUTRA_ADMIN_PASSWORD` before the first start.

## Screens

| Screen | What it does |
|---|---|
| Overview | Sales, likely next needs, new customers to call, problems to fix first |
| Companies | Every company once. Open one for the brief, orders, identity with evidence, and connections |
| Record merging | Each merge step by step: clues, points, the trained model's answer, and pairs for a person to decide |
| Robot view | The machine each customer is probably building, their parts, the missing parts, and a GST quote for them |
| Customers leaving | Customers who are silent for longer than their own rhythm, with a likely reason (needs 3 months of orders) |
| Quotes | Saved GST quotes: print, mark as sent, won or lost |
| Next needs | What each customer will probably need, why, and what is bought together |
| Lead discovery | Companies that never ordered, scored out of 100 |
| Territory | Questions in plain words by place, PIN code, industry, product, spend or last order |
| Project Radar | Live business news turned into possible new customers, and a reader for public tenders |
| Source switch | Switch one source off and see which facts become unknown. The data is not changed |
| Upload data | Excel or CSV in, with a preview of what was understood and tidied |

## Algorithms

| Job | Method |
|---|---|
| Merging | Points for each clue (`backend/entity_resolution.py`), then gradient-boosted trees for unclear cases (`backend/match_model.py`) |
| Also bought | Item-to-item cosine similarity with industry popularity; the best of five methods is chosen on each data set (`backend/needs.py`) |
| What they build | Naive Bayes over six parts lists written by us (`backend/robots.py`) |
| Who is leaving | Each silence compared with the customer's own median gap and with all gaps in the data (`backend/leaving.py`) |
| Certainty of a fact | Dempster-Shafer evidence combination (`backend/confidence.py`) |
| Time to reorder | Median days between orders (`backend/needs.py`) |
| Leads | TF-IDF with cosine similarity, plus points (`backend/leads.py`) |
| News | Word rules and points (`backend/newsradar.py`) |

| Merging test, average of 8 synthetic sets | Matches found | Wrong joins |
|---|---|---|
| A normal month of Excel data | 99.9% | 0.0% |
| Hard test: many mistakes in every record | 93.2% | 2.0% |
| Hard test: branches, sister companies, agents, renamed firms | 87.3% | 2.2% |

Measure again with `python scripts/measure_accuracy.py`. Train again with `python scripts/train_matcher.py` (needs scikit-learn; the running site does not).

## Settings

| Variable | Meaning |
|---|---|
| `DATABASE_URL` | PostgreSQL address. Without it, a SQLite file in `data/` |
| `SUTRA_ADMIN_PASSWORD` | First administrator's password |
| `SUTRA_DEMO_MODE` | `false` for real use: no sample data and no sample users |
| `SUTRA_NEWSAPI_KEY`, `SUTRA_GNEWS_KEY` | Optional news APIs for Project Radar (not yet tested with a real key) |

More: [matching](docs/MATCHING.md), [deployment](docs/DEPLOYMENT.md), [security](docs/SECURITY.md), [connecting other systems](docs/INTEGRATIONS.md).

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest backend/tests -q
```
