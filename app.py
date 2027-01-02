from flask import Flask, request, jsonify, render_template
import pandas as pd
import numpy as np
import os
from werkzeug.utils import secure_filename

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app = Flask(__name__, static_folder="static", template_folder="templates")
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024  # 50 MB limit

# Only these extensions are ever read: .csv as CSV, the rest as Excel.
ALLOWED_EXTENSIONS = ('.csv', '.xlsx', '.xls')

@app.errorhandler(413)
def too_large(error):
    # Without this, Flask answers an over-limit upload with its default
    # HTML error page, even though every endpoint here returns JSON and
    # the frontend expects an {'error': ...} body it can display.
    return jsonify({'error': 'file too large (50 MB limit)'}), 413

def detect_date_columns(df):
    date_cols = []
    for c in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[c]):
            date_cols.append(c)
        elif pd.api.types.is_numeric_dtype(df[c]):
            # Plain numbers are not dates: pd.to_datetime would read
            # values like 2020 or 1500 as nanosecond timestamps and
            # wrongly convert the whole numeric column to datetimes.
            continue
        else:
            try:
                parsed = pd.to_datetime(df[c], errors='coerce')
                # A single date-like cell used to convert the whole
                # column, turning every other text value into NaT, so
                # a notes column mentioning one date lost the rest of
                # its text in the preview and drill-down. Only treat
                # the column as dates when at least half of its
                # non-empty values actually parse as dates.
                values = df[c].dropna()
                values = values[values.astype(str).str.strip() != '']
                if len(values) and parsed.loc[values.index].notna().sum() * 2 >= len(values):
                    df[c] = parsed
                    date_cols.append(c)
            except Exception:
                pass
    return date_cols, df

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/upload', methods=['POST'])
def upload():
    if 'file' not in request.files:
        return jsonify({'error': 'no file part'}), 400
    f = request.files['file']
    if f.filename == '':
        return jsonify({'error': 'no selected file'}), 400
    filename = secure_filename(f.filename)
    if not filename:
        # A name made only of stripped characters (e.g. "...") sanitises
        # to empty, so the save path was the uploads folder itself and
        # f.save crashed with IsADirectoryError (500).
        return jsonify({'error': 'invalid filename'}), 400
    if not filename.lower().endswith(ALLOWED_EXTENSIONS):
        # Anything that was not .csv used to be saved under uploads/ and
        # then attempted as Excel, so a .txt/.png upload left a junk file
        # on disk and failed with a confusing pandas error. Reject it
        # before saving, naming the formats the app actually reads.
        return jsonify({'error': 'unsupported file type: upload a .csv, .xlsx or .xls file'}), 400
    save_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    f.save(save_path)
    # try read into pandas
    try:
        if filename.lower().endswith('.csv'):
            df = pd.read_csv(save_path)
        else:
            df = pd.read_excel(save_path)
    except Exception as e:
        # The file was already saved above, so a corrupt .xlsx/.csv that
        # pandas cannot read used to stay in uploads/ as junk (and a later
        # /aggregate on that name failed the same way). Remove the
        # unreadable copy; a cleanup failure must not mask the real error.
        try:
            os.remove(save_path)
        except OSError:
            pass
        return jsonify({'error': f'failed reading file: {e}'}), 400

    # detect numeric and date columns
    numeric_columns = df.select_dtypes(include=[np.number]).columns.tolist()
    date_columns, df = detect_date_columns(df)

    # Store dataframe in app config so drilldown can access original rows.
    # This must happen after detect_date_columns: storing the raw frame
    # left CSV date columns as text, so a YYYY-MM-DD drilldown filter
    # never matched dates the upload itself had detected and previewed.
    app.config['DATAFRAME'] = df.copy()
    preview = df.head(10).fillna('').to_dict(orient='records')
    cols = df.columns.tolist()

    return jsonify({
        'filename': filename,
        'columns': cols,
        'numeric_columns': numeric_columns,
        'date_columns': date_columns,
        'preview': preview
    })

@app.route('/aggregate', methods=['POST'])
def aggregate():
    data = request.form
    filename = data.get('filename')
    dimensions_raw = data.get('dimensions','')
    dimensions = [d.strip() for d in dimensions_raw.split(',') if d.strip()]
    measure = data.get('measure')
    agg = data.get('agg','sum')
    date_column = data.get('date_column')
    time_granularity = data.get('time_granularity','Month')

    if not filename:
        return jsonify({'error':'filename required'}), 400
    if not filename.lower().endswith(ALLOWED_EXTENSIONS):
        # Same whitelist as /upload, so a file that could never have been
        # uploaded is not read as Excel here either.
        return jsonify({'error': 'unsupported file type: upload a .csv, .xlsx or .xls file'}), 400
    file_path = os.path.join(app.config['UPLOAD_FOLDER'], secure_filename(filename))
    if not os.path.exists(file_path):
        return jsonify({'error':'file not found on server'}), 400

    try:
        if filename.lower().endswith('.csv'):
            df = pd.read_csv(file_path)
        else:
            df = pd.read_excel(file_path)
    except Exception as e:
        return jsonify({'error': f'failed reading file: {e}'}), 400

    # The UI fills every dimension dropdown with all columns, so the same
    # dimension can be picked twice; groupby then fails with a 500
    # ("cannot insert ..., already exists"). Keep each dimension once.
    dimensions = list(dict.fromkeys(dimensions))
    if len(dimensions) == 0:
        return jsonify({'error':'no dimensions provided'}), 400
    if not measure:
        return jsonify({'error':'no measure provided'}), 400
    if measure in dimensions:
        # Grouping by a column and aggregating it at the same time hit the
        # same 500; report it as the bad request it is instead.
        return jsonify({'error': f'measure cannot also be a dimension: {measure}'}), 400
    if agg not in ('sum', 'count', 'mean', 'min', 'max'):
        return jsonify({'error': f'unsupported aggregation: {agg}'}), 400
    if time_granularity not in ('Month', 'Quarter', 'Year'):
        # Anything else used to fall through to the Year branch, so a
        # mistyped granularity silently returned yearly totals.
        return jsonify({'error': f'unsupported time_granularity: {time_granularity}'}), 400
    missing = [c for c in dimensions + [measure] if c not in df.columns]
    if date_column and date_column not in df.columns:
        # A mistyped date column used to be silently ignored: the request
        # succeeded with no timeseries and no hint why. Report it like any
        # other unknown column instead.
        missing.append(date_column)
    if missing:
        return jsonify({'error': f"unknown column(s): {', '.join(missing)}"}), 400

    # coerce measure numeric
    df[measure] = pd.to_numeric(df[measure], errors='coerce')
    required = dimensions + [measure]
    df_clean = df.dropna(subset=required, how='any').copy()

    try:
        agg_map = {measure: agg if agg != 'count' else 'count'}
        grouped = df_clean.groupby(dimensions).agg(agg_map).reset_index()
        measure_col = f"{agg}_{measure}" if agg != 'count' else f"count_{measure}"
        # rename resulting numeric column
        grouped = grouped.rename(columns={measure: measure_col})
        pivot = grouped.fillna('').to_dict(orient='records')
    except Exception as e:
        return jsonify({'error': f'aggregation failed: {e}'}), 500

    result = {'pivot': pivot, 'measure_col': measure_col}

    # timeseries
    if date_column and date_column in df.columns:
        try:
            df[date_column] = pd.to_datetime(df[date_column], errors='coerce')
            df_ts = df.dropna(subset=[date_column]).copy()
            if df_ts.empty:
                # A column with no parseable dates (e.g. a text column
                # picked as the date column) used to return an empty
                # timeseries with a 200, so the chart just stayed blank
                # with no hint why. Report it in timeseries_error, the
                # channel the frontend already has for this, and keep
                # the pivot the request did compute.
                raise ValueError(f'no parseable dates in column {date_column}')
            if time_granularity == 'Month':
                df_ts['period'] = df_ts[date_column].dt.to_period('M').dt.to_timestamp()
            elif time_granularity == 'Quarter':
                df_ts['period'] = df_ts[date_column].dt.to_period('Q').dt.start_time
            else:
                df_ts['period'] = df_ts[date_column].dt.to_period('Y').dt.start_time

            metrics = {}
            for c in df_ts.columns:
                low = c.lower()
                if 'sale' in low and 'sales' not in metrics:
                    metrics['sales'] = c
                if ('purch' in low or 'purchase' in low) and 'purchases' not in metrics:
                    metrics['purchases'] = c
            metrics['measure'] = measure
            agg_cols = list(set(metrics.values()))
            for c in agg_cols:
                df_ts[c] = pd.to_numeric(df_ts[c], errors='coerce').fillna(0)

            ts = df_ts.groupby('period')[agg_cols].sum().reset_index().sort_values('period')
            ts['period'] = ts['period'].dt.strftime('%Y-%m-%d')
            result['timeseries'] = ts.fillna(0).to_dict(orient='records')
        except Exception as e:
            result['timeseries_error'] = str(e)

    return jsonify(result)

@app.route('/drilldown', methods=['POST'])
def drilldown():
    # Uses the stored original dataframe in app.config['DATAFRAME']
    df = app.config.get('DATAFRAME')
    if df is None:
        return jsonify({'error': 'No data uploaded yet'}), 400
    try:
        # silent=True: an empty or malformed JSON body returns None here
        # and gets the 400 below. Without it get_json raises BadRequest,
        # which the except clause turned into a misleading 500.
        payload = request.get_json(force=True, silent=True)
        if not isinstance(payload, dict):
            return jsonify({'error': 'JSON object with a filters object required'}), 400
        filters = payload.get('filters', {})
        if not isinstance(filters, dict):
            return jsonify({'error': 'filters must be an object mapping column names to values'}), 400
        unknown = [col for col in filters if col not in df.columns]
        if unknown:
            return jsonify({'error': f"unknown column(s): {', '.join(unknown)}"}), 400
        # Apply filters: equality-match
        filtered = df.copy()
        for col, val in filters.items():
            # try to match types: if column is datetime, parse val
            if col in filtered.columns and pd.api.types.is_datetime64_any_dtype(filtered[col]):
                # compare date part if val looks like YYYY-MM-DD
                parsed = pd.to_datetime(val, errors='coerce') if isinstance(val, str) else pd.NaT
                if pd.isna(parsed):
                    # An unparseable value used to become NaT, match no
                    # rows and return [] with a 200, so a mistyped date
                    # looked exactly like "no rows for that date".
                    return jsonify({'error': f'invalid date value for column {col}: {val!r}'}), 400
                filtered = filtered[filtered[col] == parsed]
            elif pd.api.types.is_numeric_dtype(filtered[col]) and not isinstance(val, bool):
                # Numeric columns used to match as text, so a filter value
                # of 1200 (what the chart sends for a clicked point) never
                # matched a cell stored as 1200.0: "1200" != "1200.0", and
                # drill-down silently returned no rows. Compare numbers
                # as numbers instead.
                try:
                    number = float(val)
                except (TypeError, ValueError):
                    return jsonify({'error': f'invalid numeric value for column {col}: {val!r}'}), 400
                filtered = filtered[filtered[col] == number]
            else:
                filtered = filtered[filtered[col].astype(str) == str(val)]
        # return records (limit to first 1000 rows)
        return jsonify(filtered.fillna('').to_dict(orient='records')[:1000])
    except Exception as e:
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    app.run(debug=True, port=5000)
