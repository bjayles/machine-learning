# Monitoring

How the model buyers were using did on the sales that came after it. The monthly
refresh updates these files (`hdb-resale monitor`, see
[monitoring.py](../src/hdb_resale/monitoring.py)): each new complete month is scored
once, by the model that was live, and rows are only ever added.

Each figure also shows the backtest in grey: what a model retrained every month would
have scored on the latest 12 months.

- [error.png](error.png): how far the estimates were from the real prices.
- [coverage.png](coverage.png): how often the real price fell inside the price range.

## record.csv: one row per month

| Column | Meaning |
|---|---|
| `month` | The month the sales were registered |
| `sales` | How many sales |
| `log_mae` | The average gap between estimate and price, about a % (0.045 = 4.5%): the project's main measure (ADR-0006) |
| `mdape` | Half of the estimates were within this % of the price |
| `p90_ape` | 9 in 10 estimates were within this % |
| `mae` | The average gap in S$ |
| `bias` | Whether estimates were too low (> 0) or too high (< 0) on average (0.01 = about 1%). The model carries the latest month's price level forward, so a rising market makes it too low |
| `coverage` | The share of prices inside their price range: it aims at 80% |
| `below_range`, `above_range` | The share of prices below or above their range: misses mostly above means prices rose faster than the model |
| `market_move` | The median price per m², compared with the month before (0.01 = +1%) |
| `model_data_to` | The last month the live model learned from |
| `release` | The release that was live, if one was made from that model |
| `data_accessed` | When the data was downloaded |
| `past_rows_added`, `past_rows_removed` | Sales HDB added to or removed from months already downloaded (a corrected sale counts as one of each) |

## segments.csv: each month by group

The same month, split by `group`: `location_level` (block, else street, else town:
the finest place the estimate knew), `flat_type` and `town`. Drift often starts in one
group before it shows overall. Columns `sales`, `log_mae`, `bias` and `coverage` as
above. A group with few sales swings a lot from month to month: read its `sales` first.
