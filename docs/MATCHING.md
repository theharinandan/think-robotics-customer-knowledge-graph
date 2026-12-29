# How matching works

## Short answer

| Question | Answer |
|---|---|
| What decides that two records are the same company? | Points for each clue (`backend/entity_resolution.py`). When the points are too few but the names are alike, a trained model decides (`backend/match_model.py`) |
| Which model? | Gradient-boosted decision trees: 250 trees, 29 clues, trained on 48,949 synthetic example pairs by `scripts/train_matcher.py` |
| Are the points learned? | No, we set them. The model's percentage is learned |
| When may the model join? | At 90%. At 75% if no other company nearby has the name and no detail disagrees. At 50% if the name and the city are exactly the same too. Otherwise a pair above 50% is listed for a person |
| What can it never do? | Join two different PANs, or undo a person's decision |
| Is it generative AI? | No. The same records always give the same answer |
| Does customer data leave the computer? | Not for matching |
| What is Senzing doing in the code? | It is an optional commercial engine. It is **not included** and not needed |

## Accuracy

Average of 8 synthetic sets each, not used for training (`scripts/measure_accuracy.py`). Not measured on real company data.

| Test data | Points alone: found / wrong | With the model: found / wrong |
|---|---|---|
| A normal month of Excel data | 95.3% / 0.0% | 99.9% / 0.0% |
| Hard test: many mistakes in every record | 90.4% / 0.4% | 93.2% / 2.0% |
| Hard test: branches, sister companies, agents, renamed firms | 64.1% / 0.95% | 87.3% / 2.2% |

## How SUTRA's own rules work

1. **Clean.** Names lose "Pvt Ltd", short forms are written out ("Engg", "Instt."), and Indian spellings that sound the same become equal. Phones and PINs get one format. Each GSTIN is checked; a valid one gives the PAN.
2. **Filter.** Only records that share a clue are compared (GSTIN, PAN, domain, e-mail, phone, or a similar name in the same state). For the 238 demo records that is 503 pairs instead of 28,203.
3. **Score.** Clues that agree are added up:

| Clue | Points |
|---|---|
| Same valid GSTIN | 0.98 |
| Same PAN in another state | 0.92 |
| Same company web domain | 0.48 (0.18 if several companies use it) |
| Same personal e-mail, used by one company only | 0.42 |
| Similar name | up to 0.38 |
| Same phone, used by one company only | 0.36 |
| Same city and PIN | 0.08 |
| Same first word but a different business word | minus 0.18 |

4. **Decide.** 0.72 or more: joined. 0.55 to 0.72: unclear, settled by the table below or by the trained model. Less: kept apart, unless the names are alike and the model is sure enough. Two different valid PANs are never joined, whatever else agrees.
5. **Check the group.** A weak link that alone holds two groups together is cut.
6. **Only candidate.** A record left alone joins the only company with that name in its state if nothing disagrees, at 74%, so it shows as "Likely" and never "Confirmed".

## With Senzing installed

Senzing groups the records and gives a match key such as `+NAME+TAX_ID`. SUTRA keeps its own limits on top: different valid PANs are never joined, the same valid PAN is always joined, and what a person decided wins.

## Unclear pairs

These are pairs that score 0.55 to 0.72, and pairs where one name is the other with "New" in front. (With Senzing: pairs it calls "possibly the same", or "related" with the same e-mail or phone.) SUTRA decides each one itself, stores the reason, and decides again when a new record of either company arrives. The code is `Resolver._judge` in `backend/entity_resolution.py`.

| Evidence | Decision |
|---|---|
| Same e-mail or phone, used by no other company, and the same first word in the name | Joined, 74% |
| Same name and state, and a free e-mail address that carries the company's name (`krishidrones.accounts@gmail.com`) | Joined, 74% |
| Different PANs | Kept apart |
| "New Sharma Robotics" and "Sharma Robotics" without the same PAN, as when a family divides a company | Kept apart |
| A different business word ("Sharma Automation"), town, state or company web domain | Kept apart |
| Only the name and the place agree, or more than one company fits | Kept apart |

When the evidence is thin SUTRA keeps two companies apart, because a wrong join is harder to notice than a missed one. So some records of one company stay separate until better evidence arrives. A person can correct any decision, but does not have to.

## Where the confidence number comes from

With SUTRA's own rules it is the score above. Senzing says which details agree but gives no percentage, so with Senzing SUTRA sets one for each kind of match, in `STRENGTH` in `backend/senzing_engine.py`: for example 98% for the same GSTIN, 84% for the same name and phone, 80% for the same name and company domain. Each detail that disagrees takes off 8 points. These numbers are our judgement, not measurements.

- **A company** is as sure as its weakest link.
- **A fact** (phone, address, name) uses Dempster-Shafer evidence combination, in `backend/confidence.py`. It does not depend on Senzing.
- **Labels:** Confirmed from 85%, Likely from 65%, Weak from 40%.

## Install Senzing (optional)

Senzing is not part of this project. You need to accept its [licence](https://senzing.com/end-user-license-agreement/) yourself. On Windows 11, follow the [Windows quickstart](https://senzing.com/docs/quickstart/quickstart_windows/). SUTRA finds it through the `SENZING_DIR` user variable that the installer sets.

| Setting | Meaning |
|---|---|
| `SUTRA_ENGINE=rules` | Do not use Senzing |
| `SUTRA_SENZING_LIMIT` | Records your licence allows. 500 if not set |

## Limits

- The free licence is for non-production use and 500 records. Above that, SUTRA uses its own rules for everything and says so under Proof.
- The Hard test uses about 440 records with Senzing, and 1,500 with SUTRA's own rules.
- Senzing's licence needs its written permission before anyone publishes performance figures for it. This does not affect Hard test results made with SUTRA's own rules, which is what runs without Senzing.
- The connection is tested on Windows. The Docker image does not include Senzing, so it uses SUTRA's own rules.
- Senzing's official Python kit is for Linux only. SUTRA calls Senzing's C library directly.
- Test data comes from our own generator, so results do not prove accuracy on real Think Robotics data.

## Only match

A record that holds nothing but a name and a place gives the points and the trained model little to work with. When many such records exist for one company, they also look like rivals of each other. So one more rule applies: it joins the known company when the name is the same, the PIN code is the same, and that is the only known company nearby with this name. The website shows it as "Only match". On the 12-month sample this gave 97 companies where 96 are true; before the rule it was 139. The three accuracy tests in the README did not change.
