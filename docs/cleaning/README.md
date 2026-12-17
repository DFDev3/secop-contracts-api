# Cleaning rules

How raw SECOP values become clean ones, written as tables. The tests run every example here against
the code (`tests/test_cleaning.py`), so these tables can't drift away from what the import does.
Projects 2 and 3 clean the same data with other tools: the same examples can test them.

- **[fields.csv](fields.csv):** which source field fills each column, and by which rule. `required`
  means a row without it is rejected.
- **[examples.csv](examples.csv):** each rule by example: what comes in, what goes out, and why.

In the examples, `NULL` means a missing value, an empty cell is empty text, and `ERROR` means the
value can't be read and its whole row is rejected. Moments are written in UTC.

## Rules about whole rows

| Rule | Why |
|---|---|
| No signing date, or no value: rejected | Every query sorts by one and adds up the other |
| No contract ID, entity code or entity name: rejected | The database requires them: one such row would stop the whole load |
| A negative value: rejected | It can't be a contract's value |
| A value of 0: kept, and counted | Real contracts, such as loans of property |
| Two copies of a contract: the one updated last wins | The source can repeat a contract |
| ...a copy with no update date counts as the oldest | A third of the rows have none |
| ...on a tie, the copy read last wins | It comes from the most recent download |
| Two versions of an entity: the first one read is kept, and the difference counted | One name per entity |
| More than 5% of the rows rejected: nothing is loaded | The source has changed, not the data |

Every rejected row is counted with its reason in the import's report.

The code is in `scripts/cleaning.py`; the decisions behind it are in the
[design note](../design-note.md), D3.
