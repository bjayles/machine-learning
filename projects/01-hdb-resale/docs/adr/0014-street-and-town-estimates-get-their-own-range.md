# Street and town estimates get their own price range

An estimate rests on the flat's block when the block has a recent sale; otherwise it falls back to its street, or its town (ADR-0010). Those **street and town estimates** are less precise, so they get a **price range of their own**, read off their own errors the same way as the block range (ADR-0009): the same 80% share, the same latest 3 months. Street and town are taken together: town estimates alone are about one sale a month.

ADR-0009 deferred this because those flats are few (about 3% of sales). Monitoring (step 7) then showed what one range for all costs them: on the test period, only **68.0%** of street and town prices fell inside it, against 79.3% for block estimates. The overall coverage looked right because they weigh so little in it.

## Why their own errors, over the same 3 months

On the test period (about 685 street and town sales):

| Range for street and town estimates | Inside (aim 80%) | Worst month | Width |
|---|---|---|---|
| The block range (before) | 68.0% | 45.8% | ±6.4% |
| Their own, latest 3 months (~156 sales) | 78.7% | 59.3% | ±8.9% |
| Their own, latest 6 months | 77.8% | 52.5% | ±8.8% |
| Their own, latest 12 months | 77.6% | 55.9% | ±8.5% |

The current range runs from 7.2% below the estimate to 10.3% above: lopsided, as these estimates more often come out too low. The block range barely moves without their errors: 6.8% below to 7.3% above.

A longer window was expected to be steadier with so few sales; it wasn't, and 3 months keeps one setting for both ranges. These are test-period results, so the same caveat as ADR-0009 applies: the months registered from now on are the clean check. One month's figure stays noisy (about 55 sales), so judge it on the average.

## Considered Options

- **Keep one range and document the gap.** Simpler, but a stated 80% should hold for every group of flats, not just on average.
- **Widen the block range by a fixed factor for street and town estimates.** One number to choose by hand, with nothing to keep it right as the errors change.
- **A range per location level** (street, town). The town level has too few sales for its own range.

## Consequences

`metrics/price_range.json` keeps the block range as `low` and `high` and adds `street_or_town`, with its own range and test coverage; `test_coverage` is now that of both ranges together. The API applies the range matching the estimate's location level. A kind with no estimate in one of the 3 months falls back to the range of all estimates. Older releases have a single range, which monitoring still reads as one range for all.
