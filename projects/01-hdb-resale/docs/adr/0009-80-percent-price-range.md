# An 80% price range, refreshed monthly from the model's latest errors

Each estimate comes with a **price range** meant to contain **80%** of the resale prices of flats like the one entered. It is read off the model's own backtest errors: take the ratio resale price / estimate for every sale of the **latest 3 months**, leave out the lowest and highest 10%, and multiply the estimate by the two ratios left at the ends. The range is recomputed every month, with the model (`price-range` stage, `src/hdb_resale/price_range.py`).

The current range runs from 6.8% below the estimate to 6.6% above: S$606k to S$693k for an estimate of S$650k. Its **coverage** on the test period, the share of resale prices that really landed inside, is **79.1%**, each month being checked against the range known just before it.

## Why 80%

No level is statistically right: it's a product choice, between a range narrow enough to act on and a verdict that is rarely wrong.

- **What it costs.** A listing is called high or low when its asking price falls outside the range, and by construction that also happens to prices buyers really pay: about 1 in 5 at 80%, 1 in 10 at 90%, 1 in 2 at 50%. Two flats identical in the data can differ in renovation or view, which the model doesn't see. So the verdict is worded as a fact about past sales ("above the usual range for similar flats"), not as a judgment ("overpriced").
- **Convention.** 80% and 95% are the usual pair in forecasting (Hyndman & Athanasopoulos, *Forecasting: Principles and Practice*).
- **Width comes from the model.** A lower level gives a narrower range but a verdict wrong more often. Only a better model gives a range both narrower and as reliable.

The ideal criterion, what a wrong "high" costs a buyer against a missed overpriced listing, needs data from real users, which we don't have.

## Why refreshed, and why 3 months

A range fixed once, on the validation period's errors, wears out: its coverage goes from 78.9% in the first test month to 73.7% in the last (76.7% overall), because the errors slowly spread out while staying centred on zero. Refreshing it follows the rolling backtest (ADR-0001): test what will really run.

On the validation period, windows of 1 to 12 months are practically tied (coverage 80.0% to 81.1%, widths 11.9% to 12.2%). 3 months is among the best, and the reasoning settles it: about 6,000 sales, enough not to depend on one unusual month, and short enough to follow a change in the errors.

The test results of several windows had been seen before this choice, and 3 months also did best there (79.1%, against 77.8% for 12 months). The test coverage may therefore be slightly flattering; the months registered from now on are the clean check.

## Considered Options

- **The regression's own formula for prediction intervals.** It assumes errors with a bell-shaped, constant spread; reading the range off past errors assumes only that the next month resembles the latest ones.
- **A wider range for flats on a block or street with no recent sale.** Their estimates are less precise, so one range for all flats is probably too narrow for them. Deferred: only 2% of flats are on a block with no recent sale. Adopted at step 7, once monitoring confirmed it (ADR-0014).

## Consequences

`metrics/price_range.json` holds the range and its coverage. It's committed, so each refresh shows in a diff, and it ships with the model.

The quality gate doesn't check the coverage: there's one number and no history yet to set a threshold from. Revisit the level once the estimator has users, and the method if monitoring (step 7) shows the coverage drifting away from 80%.
