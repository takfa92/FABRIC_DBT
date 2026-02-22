# Power BI M Query

Paste this in Power BI Advanced Editor and update the URL/port if needed.

```powerquery
let
    Source = Json.Document(Web.Contents("http://127.0.0.1:8000/data", [Query=[query="sales", limit="1000"]])),
    Rows = Source[rows],
    TableFromList = Table.FromList(Rows, Splitter.SplitByNothing(), null, null, ExtraValues.Error),
    Expanded = Table.ExpandRecordColumn(TableFromList, "Column1", Record.FieldNames(TableFromList{0}[Column1]))
in
    Expanded
```

If your API requires an auth header, use this pattern:

```powerquery
Json.Document(
    Web.Contents(
        "http://127.0.0.1:8000/data",
        [
            Query=[query="sales", limit="1000"],
            Headers=[Authorization="Bearer YOUR_TOKEN"]
        ]
    )
)
```
