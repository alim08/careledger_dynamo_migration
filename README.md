# DynamoDB Utilities

This repository contains a small set of Python scripts for turning historical ministry data into CSV and loading it into an AWS DynamoDB table named `Clients`.

## What’s in here

- `parse_history.py` extracts records from the source `.docx` files and writes `parsed_budget.csv`.
- `upload_to_dynamo.py` loads `parsed_budget.csv` into DynamoDB and can also normalize legacy `DOB` fields to `dob`.
- `normalize_last_helped_date.py` repairs malformed or missing `lastHelpedDate` values using parsed history data.
- `empty_table.py` deletes every item from the `Clients` table.

## Requirements

- Python 3.10+ recommended
- AWS credentials configured locally
- An AWS DynamoDB table named `Clients`
- The table is expected to use `clientId` as the partition key

Python dependencies used by the scripts:

- `boto3`
- `python-docx`

Install them with:

```bash
pip install boto3 python-docx
```

## Data flow

1. `parse_history.py` reads the source Word documents:
   - `COM HISTORIC RESTRICTED LIST 2012-2021.docx`
   - `FUMC COMMUNITY OUTREACH MINISTRY.docx`
2. It writes the cleaned output to `parsed_budget.csv`.
3. `upload_to_dynamo.py` reads that CSV and inserts rows into DynamoDB.

## Usage

### 1. Build the CSV from the source documents

```bash
python parse_history.py
```

This script looks for the two `.docx` files in the repository root and regenerates `parsed_budget.csv`.

### 2. Upload the CSV to DynamoDB

```bash
python upload_to_dynamo.py --csv parsed_budget.csv
```

The upload script:

- assigns new sequential `clientId` values
- splits names into `firstName` and `lastName`
- stores `amount` as a DynamoDB `Decimal`
- defaults empty fields to safe placeholder values

Optional flags:

- `--normalize-only` updates legacy `DOB` attributes to `dob` without uploading CSV rows
- `--csv PATH` points to a different CSV file

### 3. Repair `lastHelpedDate` values

`normalize_last_helped_date.py` is a helper used for date cleanup against the same `Clients` table. Review the script before running it, since its behavior depends on the current contents of the table and parsed CSV history.

### 4. Empty the table

```bash
python empty_table.py
```

This deletes every item from the `Clients` table. Use it only when you want a full reset.

## AWS configuration

The scripts are hardcoded to use the `us-east-1` region and the `Clients` table. Make sure your AWS credentials and table configuration match those values before running anything against production data.

## Notes

- `parsed_budget.csv` is generated output, but it is included here so the importer can run immediately.
- The parser is tuned for the historical source documents currently checked into this repository.
- If the input documents change format, the regex logic in `parse_history.py` may need updates.