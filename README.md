# Web-OLAP — Business Growth Analyzer

A Flask web app that turns an Excel or CSV file into OLAP-style analysis: upload your data, group and aggregate it, drill down into rows, and view the results as interactive Plotly charts.

## What it does

Upload a spreadsheet (sales data, purchases, or any tabular data) and the app detects numeric and date columns, shows a 10-row preview, and lets you aggregate a measure grouped by one or more dimensions, drill down into the underlying rows with filters, and see a time series grouped by month, quarter or year.

## How it works

1. **Upload** — `POST /upload` saves the file under `uploads/` (sanitised with `secure_filename`) and reads it with pandas. The dataframe is kept in memory so drill-down can reach the original rows. Numeric columns are detected by dtype; date columns are detected by dtype, or by trying `pd.to_datetime` on text columns and keeping a column only when at least half of its non-empty values parse as dates (so a text column that merely mentions one date keeps its text instead of being converted and blanked). Plain numeric columns are never treated as dates, so values like `2020` or `1500` are not misread as timestamps. The response carries the column lists and a 10-row preview.
2. **Aggregate** — `POST /aggregate` re-reads the saved file, coerces the measure to numeric, drops rows missing a dimension or the measure, then groups by the chosen dimensions (up to three) with the selected aggregation. The result column is named `{aggregation}_{measure}` (for example `sum_Sales`).
3. **Time series** — when a date column is chosen, the same request buckets rows by Month, Quarter or Year and totals the metrics. Columns whose names contain "sale" or "purch" are picked up automatically as the sales and purchases series.
4. **Drill-down** — clicking a point in the 3D chart sends that point's dimension values to `POST /drilldown`, which filters the stored dataframe and returns up to the first 1000 matching rows.
5. **Charts** — the frontend draws the aggregated table as a 3D scatter chart and the time series as a line chart with Plotly.js. The **Slice**, **Dice** and **Pivot** buttons above the 3D chart then reshape that chart in the browser (see "OLAP operations in the chart" below).

## Features

- Upload Excel (`.xlsx`, `.xls`) or CSV files, up to 50 MB
- Automatic detection of numeric and date columns
- 10-row data preview after upload
- Aggregation: group a measure by one or more dimensions (sum, count and other aggregations)
- Drill-down: filter the original rows by column values (returns up to 1000 rows)
- Time series: totals over time grouped by month, quarter or year, with sales and purchase columns picked up automatically when their names match
- Interactive charts with Plotly.js: a 3D scatter chart for aggregated results and a time-series line chart
- Sample dataset included (`sample_data.xlsx`) so you can try it without your own file

## Tech stack

- Flask — web framework
- Pandas and NumPy — data loading and analysis
- OpenPyXL — reading Excel files
- Werkzeug — WSGI utilities and secure file uploads
- Plotly.js 2.26.1 (CDN) — interactive charts

## How to run

You need Python 3.9+.

```bash
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000/ in your browser.

## How to use

1. Start the app (`python app.py`) and open http://127.0.0.1:5000/ in your browser.
2. Upload a file: try the included `sample_data.xlsx`, or your own Excel (`.xlsx`, `.xls`) or CSV file (up to 50 MB). The app detects the numeric and date columns and shows a 10-row preview of your data.
3. Build an analysis: pick up to three dimensions, a numeric measure and an aggregation (sum by default), then click **Build OLAP & Charts**. The aggregated table appears with a 3D scatter chart.
4. Add a time series: choose a date column and a granularity — Month, Quarter or Year. Columns with "sale" or "purchase" in their name are picked up automatically for the time-series line chart.
5. Explore the chart: use **Slice**, **Dice** and **Pivot** above the 3D chart to filter or swap its axes, and click any 3D point to drill down into the original rows behind it (up to the first 1000 matching rows).

## API reference

The frontend talks to these same endpoints, so anything the UI can do is also scriptable with `curl` or any HTTP client. All endpoints return JSON.

### `GET /`

Serves the frontend (`templates/index.html`).

### `POST /upload`

Upload a file as multipart form data, with the file in the `file` field. The file is saved under `uploads/` and read with pandas; the dataframe is kept in memory so drill-down can reach the original rows.

```bash
curl -F "file=@sample_data.xlsx" http://127.0.0.1:5000/upload
```

Returns the saved filename, the full column list, the detected numeric and date columns, and a 10-row preview. For the included sample file the response looks like this (dates come back as strings):

```json
{
  "filename": "sample_data.xlsx",
  "columns": ["Date", "Region", "Product", "Sales", "Purchases", "Profit"],
  "numeric_columns": ["Sales", "Purchases", "Profit"],
  "date_columns": ["Date"],
  "preview": [
    { "Date": "Wed, 31 Jan 2024 00:00:00 GMT", "Region": "North", "Product": "Widget A", "Sales": 1200, "Purchases": 800, "Profit": 400 }
  ]
}
```

Errors: `file too large (50 MB limit)` (HTTP 413, JSON like every other error here) when the upload exceeds 50 MB; otherwise all HTTP 400: `no file part` when the request has no file, `no selected file` when the filename is empty, `invalid filename` when the filename sanitises to nothing (for example a name made only of dots), `unsupported file type: upload a .csv, .xlsx or .xls file` when the extension is not one of those three (rejected before anything is saved), and `failed reading file: ...` when pandas cannot read the file (the unreadable copy is removed from `uploads/` instead of being left there).

### `POST /aggregate`

Send form fields: `filename` (required — the name returned by `/upload`), `dimensions` (required — comma-separated, up to three), `measure` (required — a numeric column), `agg` (optional, default `sum` — the UI offers `sum`, `count`, `mean`, `min` and `max`), `date_column` (optional) and `time_granularity` (`Month`, `Quarter` or `Year`; default `Month` — any other value, including lowercase spellings, is rejected).

```bash
curl -X POST -F "filename=sample_data.xlsx" -F "dimensions=Region" \
  -F "measure=Sales" -F "agg=sum" http://127.0.0.1:5000/aggregate
```

Returns the grouped rows under `pivot` and the result column name under `measure_col` (for example `sum_Sales`). When a date column is given, the response also includes `timeseries` — the sales, purchases and measure columns totalled per period — or `timeseries_error` if the time series could not be built. That includes picking a column with no parseable dates as `date_column` (for example a text column): the pivot still returns, with `timeseries_error: "no parseable dates in column ..."` instead of an empty time series and a blank chart.

Errors: `filename required`, `file not found on server`, `no dimensions provided`, `no measure provided`, `measure cannot also be a dimension: ...` (pick a different column for the measure than for the dimensions), `unsupported aggregation: ...` (anything other than `sum`, `count`, `mean`, `min` or `max`), `unsupported time_granularity: ...` (anything other than `Month`, `Quarter` or `Year` — a mistyped value is rejected instead of silently returning yearly totals) and `unknown column(s): ...` when a dimension, the measure or a given `date_column` is not a column in the file (all 400); `aggregation failed: ...` (500). A mistyped `date_column` is reported this way instead of silently returning a result with no time series. Choosing the same dimension twice is harmless — duplicates are dropped before grouping, so the result is grouped by that dimension once.

### `POST /drilldown`

Send a JSON body with a `filters` object mapping column names to values. Values match by equality; date columns accept `YYYY-MM-DD` values.

```bash
curl -X POST -H "Content-Type: application/json" \
  -d '{"filters": {"Region": "North"}}' http://127.0.0.1:5000/drilldown
```

Returns up to the first 1000 matching rows from the most recently uploaded file. Errors (all HTTP 400): `No data uploaded yet` when no file has been uploaded in this run, `unknown column(s): ...` when a filter names a column that is not in the uploaded file, `invalid date value for column ...: ...` when a filter on a date column is not a parseable date string (instead of silently returning an empty list), `invalid numeric value for column ...: ...` when a filter on a numeric column is not a number, `JSON object with a filters object required` when the body is empty, malformed JSON or not an object, and `filters must be an object mapping column names to values` when `filters` is not an object.

## Reading the results

- **Pivot rows are sorted by the dimensions:** the backend groups with pandas `groupby`, so rows come back ordered by the chosen dimension values, not by the size of the result. There is no "top N" or sort-by-measure option — scan the measure column (named like `sum_Sales`) for the largest groups.
- **`count` counts usable rows:** rows whose measure is missing or non-numeric are dropped before grouping, so `count_<measure>` is the number of remaining rows in each group, not the raw number of rows in the file. `mean`, `min` and `max` are likewise computed over those remaining rows only.
- **The time series always totals:** whatever aggregation you pick for the pivot, the time-series chart sums each metric per period. Each point is dated with the first day of its period (`YYYY-MM-DD`), and periods with no rows are simply absent — the line joins across the gap instead of dropping to zero.
- **The 3D chart maps dimensions to axes:** the first dimension is X, the second is Y (or the first again when only one dimension is chosen) and the third is Z (or the row number when fewer than three are chosen); marker size follows the aggregated measure. With one dimension the chart is therefore a shape aid, not extra information — the pivot table holds the exact values.

## Drill-down filter matching

Filters are applied one after another, so multiple filters narrow the result (logical AND) rather than widening it. How a value matches depends on the column type:

- **Text columns match as strings, numeric columns as numbers:** text compares exactly, including case, so `{"Region": "North"}` matches only `North`. Numeric columns compare numerically, so a filter value of `1200` or `"1200"` matches a cell stored as `1200.0` — the value the chart sends for a clicked point no longer has to match the cell's text formatting. A non-numeric filter value for a numeric column (for example `{"Sales": "abc"}`) returns HTTP 400 `invalid numeric value for column ...` instead of an empty list.
- **Date columns match the exact timestamp:** a `YYYY-MM-DD` filter value is parsed to midnight at the start of that day and compared for equality, so it only matches rows whose timestamp is exactly midnight. Rows with a time component (for example `2024-01-31 14:30`) will not match a date-only filter. Dates detected at upload are stored as timestamps for drill-down — including text dates in a CSV file — so filter with the `YYYY-MM-DD` date shown in the preview, even if the file itself used a different format such as `31/01/2024`.
- **Empty filters return everything (up to the cap):** sending `{"filters": {}}` returns the first 1000 rows of the most recently uploaded file, unfiltered.
- **Unknown column names error:** filtering on a column that does not exist in the uploaded file returns HTTP 400 with `unknown column(s): ...`, rather than an empty result — check the column names from the `/upload` response first.

## OLAP operations in the chart

After **Build OLAP & Charts** renders the 3D chart, an **OLAP Ops** bar appears above it with **Slice**, **Dice** and **Pivot** buttons. These three operations run entirely in the browser on the points already drawn — they do not call the backend, re-aggregate, or change the pivot table, the time-series chart, or the uploaded data:

- **Slice** asks which axis to slice on (`x` or `y` — the first or second dimension), then which value to keep, listing the values currently on that axis. Only points whose value on that axis matches exactly (as text) stay on the chart. Cancelling either prompt, or entering an axis other than `x`/`y`, leaves the chart unchanged.
- **Dice** asks for the X values to keep and the Y values to keep (comma-separated; leave either blank to ignore that axis), then an optional Z minimum and maximum. Note that Z is the third dimension (or the row number when fewer than three dimensions are chosen), not the aggregated measure — the measure only drives marker size and colour. Points whose Z is not numeric are kept regardless of the Z range.
- **Pivot** swaps the X and Y axes of the chart, axis titles included. Clicking **Pivot** again swaps them back. Z is unchanged.

Slice and Dice filter the chart as it currently stands, so applying them one after another narrows the points further each time. There is no reset button — click **Build OLAP & Charts** again to redraw the full chart from the aggregation. To see the raw rows behind a point, click the point itself: that sends its dimension values to `POST /drilldown` and lists the matching original rows below the charts.

## Preparing your data

The app reads the first row as column names (pandas' default for both `read_csv` and `read_excel`), so keep one header row and one record per row below it — no merged title rows above the headers.

- **Measure column:** values are coerced with `pd.to_numeric(..., errors='coerce')`, so text like `1,200` or `₹1200` becomes missing and that row is dropped from the aggregation. Store measures as plain numbers.
- **Dimension columns:** rows missing a value in any chosen dimension (or in the measure) are dropped before grouping, so blank dimension cells silently exclude those rows from totals.
- **Date column:** for the time series, values are parsed with `pd.to_datetime` and rows whose date cannot be parsed are excluded from the time series (they still count in the grouped aggregation). If no value in the chosen column parses as a date at all, the response carries `timeseries_error` naming the column instead of an empty time series. Use a consistent format such as `YYYY-MM-DD`.
- **Sales / purchases series:** the first column whose name contains `sale` is used as the sales series and the first containing `purch` as purchases, so name those columns clearly (for example `Sales` and `Purchases`, as in `sample_data.xlsx`) and avoid extra columns that also contain those words.
- **File type:** only `.csv`, `.xlsx` and `.xls` uploads are accepted — `.csv` is read as CSV and `.xlsx`/`.xls` as Excel. Any other extension is rejected with `unsupported file type` before the file is saved, so do not rename other formats to those extensions.

## Troubleshooting

- **Port 5000 already in use:** the app binds port 5000 (`app.run(debug=True, port=5000)` in `app.py`). Stop the other process using the port, or change the port in `app.py`.
- **Upload fails or the file can't be read:** only `.csv`, `.xlsx` and `.xls` are accepted; any other extension fails with `unsupported file type: upload a .csv, .xlsx or .xls file` and nothing is saved. A file with an accepted extension that pandas still cannot read fails with `failed reading file: ...` and the unreadable copy is removed from `uploads/`. Files over 50 MB are rejected with HTTP 413 and a JSON `file too large (50 MB limit)` error.
- **Drill-down says "No data uploaded yet":** upload a file first — drill-down filters the rows of the most recently uploaded file.

## Configuration and safety notes

There is no settings file or environment variable to configure — the few knobs are constants at the top of `app.py`:

- **Port and debug mode:** the app starts with `app.run(debug=True, port=5000)`. Debug mode enables Flask's auto-reloader and interactive debugger, which is convenient locally but must not be exposed on a public network. Before hosting it anywhere shared, set `debug=False` and serve it behind a proper WSGI server instead of the built-in development server.
- **Upload size:** `MAX_CONTENT_LENGTH` is set to `50 * 1024 * 1024`, so uploads over 50 MB are rejected with HTTP 413 and a JSON `file too large (50 MB limit)` error.
- **Upload folder:** files are saved under `uploads/` next to `app.py`; the folder is created automatically at startup (`os.makedirs(UPLOAD_FOLDER, exist_ok=True)`). Successfully read uploads are never deleted automatically, so clear `uploads/` yourself when you no longer need the data; only a file pandas cannot read is removed, at upload time.
- **Filenames:** uploaded names are passed through Werkzeug's `secure_filename` before saving, so path separators and other unsafe characters in a filename are stripped rather than used as-is.
- **No authentication:** as noted under Limitations, there is no login — treat anyone who can reach the running app as able to upload files and read drill-down rows.

## Limitations

- **Drill-down data is in memory only:** the uploaded dataframe is kept in `app.config` for the current run, so restarting the app clears it — drill-down then reports `No data uploaded yet` until you upload a file again. Aggregation is unaffected, because `/aggregate` re-reads the saved file from `uploads/` on disk.
- **One file at a time for drill-down:** each upload replaces the stored dataframe, so drill-down always filters the most recently uploaded file.
- **Same-name uploads overwrite:** uploading a file whose name already exists under `uploads/` replaces the saved copy.
- **Files over 50 MB are rejected** with an HTTP 413 JSON error (`file too large (50 MB limit)`).
- **Single process, no accounts:** there is no login and no per-user storage — anyone with access to the running app sees the same uploaded files.

## Project structure

```
Web-OLAP/
├── app.py             # Flask backend: upload, aggregate, drill-down, time series
├── templates/
│   └── index.html     # Frontend: upload form, OLAP controls, Plotly charts
├── static/
│   └── style.css      # Frontend styling
├── uploads/           # Created at runtime; uploaded files are stored here
├── requirements.txt   # Flask, pandas, openpyxl, numpy, werkzeug
└── sample_data.xlsx   # Sample dataset to try the app with
```
