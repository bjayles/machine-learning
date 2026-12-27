# Resale Flat Check: price estimates for HDB resale flats

Estimating fair resale prices of Singapore HDB flats so a buyer can judge
whether a listing's asking price is reasonable.

## Language

### Market

**Resale transaction**:
A completed resale of an HDB flat, registered with HDB. One row of the source data.
_Avoid_: Sale, deal, record

**Resale price**:
The price recorded in a resale transaction.
_Avoid_: Sale price, transaction price

**Registration month**:
The month a resale transaction was registered with HDB, weeks after the deal was agreed.
_Avoid_: Sale month, transaction date

**Listing**:
A flat currently advertised for resale, with an asking price.
_Avoid_: Ad, offer

**Asking price**:
The price a seller requests in a listing.
_Avoid_: List price

### Estimator output

**Estimate**:
The model's single best guess of a flat's resale price.
_Avoid_: Valuation (reserved for licensed valuers), prediction

**Price range**:
The interval expected to contain a stated share of resale prices for flats like the one entered.
_Avoid_: Confidence interval, error bars

**Coverage**:
The share of real resale prices that landed inside their price range. Not to be confused with test coverage, the share of the code the tests run.
_Avoid_: Accuracy, hit rate

**Verdict**:
Fair, high, or low: where a listing's asking price sits relative to its price range.
_Avoid_: Rating, score

**Location level**:
The finest place an estimate rests on: the block, its street, or its town when neither has a recent sale. The coarser, the less precise.
_Avoid_: Fallback level, granularity

### Data and validation

**Snapshot**:
A full, unmodified copy of the source dataset as downloaded on a given date.
_Avoid_: Dump, extract

**Backtest window**:
One step of the rolling backtest: train on registration months up to T (all of them, or only the latest N), test on month T+1.
_Avoid_: Fold, split

**Release**:
A named, published version of the code with the exact model that goes with it: `hdb-resale_YY.MM.N`, from the latest month learned from (ADR-0011).
_Avoid_: Version, build

**Quality gate**:
The CI check a change must pass to merge: its committed metrics are fresh, no worse than main's on validation, and good enough on test (ADR-0008).
_Avoid_: Model test (tests check the code; the gate checks the model)

**Monthly refresh**:
The change that retrains the model on a new snapshot, proposed once a month by a scheduled job (ADR-0013).
_Avoid_: Retrain PR, data update

**Normal month**:
A monthly refresh whose newest test month looks like the previous ones (its sales, its error, its coverage, and no lost rows), so it may merge without a human (ADR-0013).
_Avoid_: Healthy month, sanity check

**Live month**:
A complete month of sales after the deployed model's training data, scored once by monitoring with the model that was live then.
_Avoid_: Production month, out-of-sample month

**Revision**:
A sale HDB added to or removed from a month an earlier snapshot already had (a corrected sale counts as one of each).
_Avoid_: Data change, restatement
