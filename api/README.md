# NestedContainersCalculator - Backend API

The Python crate model supports nested containers. Add a nested crate to a
`DropTable` with `add_nested_crate(crate, probability)`. The probability passed
is the chance of receiving that crate from one opening of its parent. `Crate`
contains only its name and drop tables; each received nested crate is opened
exactly once. Pass `crate_number` to `probability` to set the number of active
crate openings, and `item_quantity` to set the number of target items sought.
Drop-table names are assigned automatically as `<crate name> slot <index>`,
using one-based indices. `required` can specify prerequisite drops that must
already be owned.

Use `DropTable.add_group(name, cardinality, probability, compensation)` for a
group whose member names are not modeled individually. The group is treated as
one drop-table outcome; each successful roll awards one previously unowned
member, uniformly among remaining members. Once all members are owned, further
group rolls award the configured compensation `Drop`, including its quantity.
Pass `Drop('Credits', quantity=5000)` to configure compensation. Drop quantities
are awarded together on a successful roll. Probability queries return the chance
of obtaining at least `item_quantity`, so a drop can pass the requested amount
without landing exactly on it. Pass `owned={group_name: count}`
(for example, `owned={'Rare ships': 2}`) to specify partial group ownership;
using the group name in a nested drop's `required` list requires all members of
that group.

In serialized crate data, each drop's `required` field is the list of nested
crate names that require that drop. The `quantity` field is how many copies the
drop awards on a successful roll; `item_quantity` is the minimum sought in the
probability query. Requirements declared on a nested crate drop are serialized
separately as `requirements`.

To keep each crate in its own `{crate.name}.json` file, save the root crate with
`crate.save(directory)`. This writes nested crates into the same directory and
stores file references instead of duplicating their contents. Load the complete
crate tree with `Crate.load(path_to_root_json)`.
Each saved crate JSON has its existing crate content under `data`; arbitrary
JSON-compatible metadata belongs to the crate and is stored alongside `data`.
`save(..., metadata={...})` merges overrides into that crate's metadata, with
the supplied values taking precedence. Nested crates retain their own metadata.
Retrieve metadata without loading the crate tree with
`Crate.load_metadata(crate_name, directory)`. For example:

```python
crate = Crate('Gift', drops, metadata={'source': 'unknown', 'region': 'EU'})
crate.save(
    'crates',
    metadata={'source': 'event page'},
)
metadata = Crate.load_metadata('Gift', 'crates')
```

Plot the probability of obtaining at least a requested quantity against the
number of opened crates with `crate.plot(item, item_quantity=...)`. The default
window is 0–50 crates and the plot stops at the first sampled probability of
50%. Set `step` to sample fewer points, `window=(start, end)` to select a
different range, or `stop_probability=None` to disable threshold-based stopping.
The same arguments can be passed to `crate.as_image(...)` to produce a PIL image.
For example:

```python
figure = crate.plot(
    'New Jersey',
    item_quantity=1,
    step=20,
    window=(0, 500),
)
```

Calling `crate.plot()` without an item retains the drop-table bar chart.
For a frontend that draws its own charts, use `crate.plot_raw_data(...)`.
It returns a JSON-serializable chart description with a chart `type`, `title`,
axis labels and formats, and series of `{x, y}` points. With an item argument it
returns the probability curve; without one it returns a `multiple` chart object
containing one bar chart per drop table:

```python
chart_data = crate.plot_raw_data(
    'New Jersey',
    item_quantity=1,
    step=20,
    window=(0, 500),
)
```

The y values are probabilities between 0 and 1; `y_axis.format` indicates they
should be displayed as percentages. A frontend can return this object as JSON
from an API endpoint and render it with any charting library.

```python
battle_forged = Crate(
    'Battle Forged',
    DropTable(**{'New Jersey': (1, 0.02)}),
)

golden_gifts = DropTable()
golden_gifts.add_nested_crate(
    battle_forged,
    0.10,
    required=['Ship A', 'Ship B'],
)
golden_gift = Crate('Golden Gift', golden_gifts)

santa_gifts = DropTable()
santa_gifts.add_nested_crate(golden_gift, 0.05)
santa_gift = Crate("Santa's Gift", santa_gifts)

print(santa_gift.probability(
    'New Jersey',
    crate_number=20,
    owned=['Ship A', 'Ship B'],
))
```

The rates in this example are illustrative; replace them with the rates for
the crates being modeled.

## Flask API

Run the API with `flask --app api run`. The default crate directory is
`templates`; create a different app with `create_app(crate_directory)` to use
another storage directory. The JSON endpoints are:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/crates` | List stored crate names |
| `GET` | `/crates/<name>` | Return serialized crate data |
| `GET` | `/crates/<name>/metadata` | Return crate metadata |
| `POST` | `/crates/<name>/probability` | Calculate an item probability |
| `POST` | `/crates/<name>/plot` | Return frontend-ready chart data |
| `POST` | `/crates/<name>/image` | Return a ready-to-display PNG image |

Probability requests use a JSON object such as
`{"item":"New Jersey","crate_number":20,"item_quantity":1,"owned":[]}`.
Plot requests accept `item`, `item_quantity`, `step`, `window`,
`stop_probability`, and `owned`; omit `item` to get the drop-table charts.
Image requests accept the same JSON fields and return an `image/png` response
generated in memory, with no image file written to disk. Invalid inputs return
JSON errors with an appropriate HTTP status.

In this example, the result is the chance of getting at least one New Jersey
from 20 Santa's Gifts, accounting for the nested drop probabilities. Probabilities
within one drop table are mutually exclusive outcomes; separate drop tables are
independent rolls. Every prerequisite in `required` must either be in the
initial `owned` inventory or have been obtained during an earlier opening. A
drop unlocked by items from an opening becomes eligible on the next opening.

Optional pity rules can be configured per drop table with a mapping such as
`pity={'X': N, 'Y': M}`. Each target has an independent counter. After `N`
distinct non-X drops have been obtained from that table since X was last
obtained, the following roll from the table guarantees X. Obtaining X anywhere
in the nested crate opening resets only X's pity counter. If several targets
are due on the same roll, the first due target in the mapping is guaranteed;
the other due counters remain active for subsequent rolls.
For a group, configure pity against the group name; member items are never
tracked as separate pity targets.

```python
DropTable(
    pity={'Rare Ship': 3},
    **{'Rare Ship': (1, 0.01), 'Ship A': (1, 0.49), 'Ship B': (1, 0.50)},
)
```

```python
droptable = DropTable(...)
droptable.add_group(
    'Rare ships',
    cardinality=4,
    probability=0.05,
    compensation=Drop('Credits', quantity=5000),
)
```
