import boto3

# Connect to AWS
dynamodb = boto3.resource('dynamodb', region_name='us-east-1') 
table = dynamodb.Table('Clients')

def wipe_table():
    print("Scanning for items to delete...")
    
    # We only need the partition key (clientId) to delete an item
    response = table.scan(ProjectionExpression="clientId")
    items = response.get('Items', [])
    
    deleted_count = 0
    
    # Use batch_writer to delete items quickly in chunks
    with table.batch_writer() as batch:
        for item in items:
            batch.delete_item(Key={'clientId': item['clientId']})
            deleted_count += 1
            
    # If the table has a lot of data, DynamoDB paginates the scan results
    while 'LastEvaluatedKey' in response:
        response = table.scan(
            ProjectionExpression="clientId", 
            ExclusiveStartKey=response['LastEvaluatedKey']
        )
        with table.batch_writer() as batch:
            for item in response.get('Items', []):
                batch.delete_item(Key={'clientId': item['clientId']})
                deleted_count += 1

    print(f"Success! Deleted {deleted_count} items. The Clients table is now completely empty.")

if __name__ == "__main__":
    wipe_table()
    input("\nPress Enter to exit...")