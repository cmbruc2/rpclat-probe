# rpclat-probe

`rpclat` reads a list of JSON-RPC endpoints, sends a few `eth_blockNumber`
calls to each one, and prints median, min and max round-trip time next to the
newest block number and how old that block is. Everything is standard library
Python, so there is nothing to install.

## Quick start

python src/rpclat.py endpoints.txt --samples 5

The endpoints file holds one endpoint per line. A label is optional; when it is
missing the URL is used as the label.

```
# local nodes first
local http://127.0.0.1:8545
backup http://10.0.0.5:8545
https://rpc.internal:8545
```

## Flags

| flag | default | what it does |
| --- | --- | --- |
| `endpoints` | required | path to the endpoints file |
| `--samples` | `5` | `eth_blockNumber` calls per endpoint |
| `--timeout` | `5.0` | per-request timeout in seconds |
| `--json` | off | print results as JSON instead of a table |
| `--db` | off | sqlite file that keeps a run history |

## Sample output

```
$ python src/rpclat.py endpoints.txt --samples 3
endpoint           ok   median      min      max      block   age_s
--------------------------------------------------------------------
local              yes      4.2      3.1      6.8   21451233     2.4
backup              no        -        -        -          -       -
rpc.internal       yes     38.7     35.2     44.0   21451231     4.1

failures:
  backup: <urlopen error timed out>
```

## Exit codes

| code | meaning |
| --- | --- |
| `0` | every endpoint answered |
| `1` | at least one endpoint failed |
| `2` | bad arguments or an unreadable endpoints file |

## Run history

python src/rpclat.py endpoints.txt --db history.sqlite

Each run appends one row per endpoint to the `runs` table. The database is
created on first use.

## Tests

python -m unittest discover -s tests

The tests never touch the network; probe results are built by hand.
