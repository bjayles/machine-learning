# The API looks up what it can, refuses what it can't estimate, and stores no inputs

The API (`src/hdb_resale/api.py`, over `estimator.py`) takes what a listing says and translates it into the model's inputs: the floor becomes a storey range, the flat model its design family, and the lease start year the remaining lease. Three rules shape it.

## Look up the town and the lease instead of asking

The buyer enters a block and a street, and the API finds the town and the lease start year in a table built from past sales (`places` stage, `models/places.json`, shipped with the model). In the snapshot, no street lies in two towns, and only 1 block in 9,761 has sales with two lease start years (11 sales against 1, so the most frequent wins).

Asking would invite mistakes the model can't notice. The same flat of Ang Mo Kio entered as Queenstown gets an estimate 12% higher, without any warning.

Only a place with no past sale needs more: its lease start year for a new block, and its town too for a new street. The estimate then falls back to the street or the town, and the reply says so (`location_level`). A town or year that contradicts the table is refused, not silently replaced.

## Refuse a flat unlike any the model learned from

For a value with no recent sale, such as a 60th floor, the model has no level and would treat it as its reference one, the lowest floors. The API checks first (`HedonicRegression.unseen()`) and refuses, naming the field: no estimate is better than a wrong one that looks normal.

## Store no inputs

An address and an asking price say something about the person asking, and nothing needs them: monitoring (step 7) can compare estimates with newly published sales. So the API logs technical facts only (route, status, duration, location level), and:

- inputs travel in the request's body, not in the URL, which servers tend to log;
- error replies name the field and the reason, never the value;
- a crash is logged by its type and place in the code, without its message;
- the web server's own access log is off, since it holds IP addresses and raw URLs.

A test sends recognisable values and checks that none reaches our logs or the error replies.

## Consequences

- The remaining lease is approximate: the start month isn't known, so the API counts from mid-year, at most 6 months off. On the 2,245 sales of September 2026, its estimates are within 0.5% (mostly rounding to S$1,000) of the model's own for 93%, and within 2.1% for all.
- Street names must be written as in the source data ("AVE 10", not "Avenue 10"). An unknown spelling is refused unless the town is entered, and the demo page will offer the names to choose from.
- We won't know what buyers search for. Storing it later would need a privacy notice and a retention period.
- Hosting must follow the same rules: check what the platform logs by default before opening the API.
