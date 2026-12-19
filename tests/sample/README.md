# A tiny made-up sample

24 invented rows, in the format the source sends and the import saves. CI loads them with the real
import command and then runs the data checks on them. No real entity, supplier or contract is here.

Don't load it into the database that holds the real sample: an import adds, it doesn't replace.

| Rows | What they are for |
|---|---|
| 0001, 0023 | Signed in the first and the last minutes of the slice |
| 0002, 0007 | Signed late on a month's last day: the next month in UTC |
| 0004, 0005 | Signed at the same moment |
| 0008, 0022 | `No Definido`, the source's way of writing a missing value |
| 0009 | Worth 0, and right: a loan of property (*comodato*) |
| 0013 | Ends before it starts (a warning of the data checks) |
| 0014 | Paid more than its value (a warning) |
| 0015 | Worth 0, and not a loan (a warning) |
| 0018 | Twice: the newer copy must win |
| 0019 | No value, so it's rejected: 1 in 24, under the 5% limit |

So 24 rows become 22 contracts from 3 entities.
