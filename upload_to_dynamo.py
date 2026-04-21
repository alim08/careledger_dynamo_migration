import csv
import argparse
import boto3
from decimal import Decimal

# 1. Connect to AWS
dynamodb = boto3.resource('dynamodb', region_name='us-east-1') 
clients_table = dynamodb.Table('Clients') 

def normalize_dob_attribute():
    """Renames legacy 'DOB' attribute to 'dob' for existing items."""
    scan_kwargs = {
        "ProjectionExpression": "clientId, DOB, dob"
    }
    updated_count = 0

    while True:
        response = clients_table.scan(**scan_kwargs)
        items = response.get('Items', [])

        for item in items:
            client_id = item.get('clientId')
            if not client_id:
                continue

            has_upper = 'DOB' in item
            has_lower = 'dob' in item
            if not has_upper:
                continue

            if has_lower:
                clients_table.update_item(
                    Key={'clientId': client_id},
                    UpdateExpression='REMOVE #legacyDob',
                    ExpressionAttributeNames={'#legacyDob': 'DOB'}
                )
            else:
                clients_table.update_item(
                    Key={'clientId': client_id},
                    UpdateExpression='SET #dob = #legacyDob REMOVE #legacyDob',
                    ExpressionAttributeNames={
                        '#dob': 'dob',
                        '#legacyDob': 'DOB'
                    }
                )

            updated_count += 1

        last_key = response.get('LastEvaluatedKey')
        if not last_key:
            break
        scan_kwargs['ExclusiveStartKey'] = last_key

    return updated_count

def get_next_client_id():
    """Finds the highest numeric clientId currently in the table and adds 1."""
    max_numeric_id = 0
    scan_kwargs = {"ProjectionExpression": "clientId"}

    while True:
        response = clients_table.scan(**scan_kwargs)
        items = response.get('Items', [])

        for item in items:
            raw_id = item.get('clientId')
            try:
                numeric_id = int(str(raw_id))
            except (TypeError, ValueError):
                # Skip UUIDs or any non-numeric clientId values.
                continue

            if numeric_id > max_numeric_id:
                max_numeric_id = numeric_id

        last_key = response.get('LastEvaluatedKey')
        if not last_key:
            break
        scan_kwargs['ExclusiveStartKey'] = last_key

    return max_numeric_id + 1

def split_full_name(full_name):
    """Splits a single name string into First and Last names."""
    if ',' in full_name:
        parts = full_name.split(',', 1)
        first_name = parts[1].strip() or "Unknown"
        last_name = parts[0].strip() or "Unknown"
        return first_name, last_name
    
    parts = full_name.split(' ', 1)
    if len(parts) > 1:
        first_name = parts[0].strip() or "Unknown"
        last_name = parts[1].strip() or "Unknown"
        return first_name, last_name
    
    return full_name.strip(), "Unknown"

def run_migration(csv_filename, normalize_only=False):
    print("Starting DynamoDB Clients Migration...")
    normalized_count = normalize_dob_attribute()
    if normalized_count:
        print(f"Normalized {normalized_count} existing entries from 'DOB' to 'dob'.")
    else:
        print("No legacy 'DOB' entries found to normalize.")

    if normalize_only:
        print("Normalization-only mode complete. No CSV rows were uploaded.")
        return
    
    next_new_id = get_next_client_id()
    entries_added = 0

    with open(csv_filename, 'r', encoding='utf-8') as csvfile:
        csv_reader = csv.DictReader(csvfile)
        
        with clients_table.batch_writer() as batch:
            for row in csv_reader:
                raw_name = (row.get('Name') or '').strip()
                if not raw_name:
                    continue
                
                first_name, last_name = split_full_name(raw_name)
                
                # Convert amount to Decimal for DynamoDB
                try:
                    amount_val = Decimal(str(row.get('Amount', '0.00')))
                except:
                    amount_val = Decimal('0.00')

                # DynamoDB does not allow empty string attribute values.
                purpose = (row.get('Category') or '').strip() or 'Unknown'
                last_helped_date = (row.get('Date') or '').strip() or '0000-00-00'
                
                # --- EXACT SCHEMA MAP ---
                # Every row gets inserted with a new, incremented clientId
                item = {
                    'clientId': str(next_new_id),
                    'firstName': first_name,
                    'lastName': last_name,
                    'dob': '0000-00-00',
                    'purpose': purpose,
                    'lastHelpedDate': last_helped_date,
                    'amount': amount_val
                }
                
                batch.put_item(Item=item)
                
                next_new_id += 1
                entries_added += 1
                
    print(f"Migration Complete! Successfully added {entries_added} separate entries.")
    input("\nPress Enter to exit...")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Upload parsed budget data to DynamoDB.")
    parser.add_argument(
        '--csv',
        default='parsed_budget.csv',
        help='Path to CSV file to upload (default: parsed_budget.csv)'
    )
    parser.add_argument(
        '--normalize-only',
        action='store_true',
        help="Only normalize legacy 'DOB' fields to 'dob' and skip CSV upload"
    )
    args = parser.parse_args()

    run_migration(args.csv, normalize_only=args.normalize_only)