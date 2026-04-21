import re
import csv
import docx

def extract_text_from_docx(file_path):
    """Extracts all text from paragraphs and tables in a Word document."""
    doc = docx.Document(file_path)
    raw_lines = []
    
    for para in doc.paragraphs:
        if para.text.strip():
            raw_lines.append(para.text.strip())
            
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                text = cell.text.strip()
                if text:
                    for line in text.split('\n'):
                        if line.strip():
                            raw_lines.append(line.strip())
                            
    return raw_lines

def parse_historic_data(raw_lines):
    """Uses Regex to extract Date, Amount, Name, and Category/Notes."""
    parsed_data = []
    error_log = []
    
    # 1. Update regex to capture an optional year if it was typed (e.g. 5/14 or 5/14/22)
    date_pattern = re.compile(r'^"?(\d{1,2}/\d{1,2}(?:/\d{2,4})?)')
    
    # 2. Add regex to find the year headers in the document (e.g., "START 2013")
    year_pattern = re.compile(r'START\s+(\d{4})')
    
    # Track the current year as we loop through. Default to 2012 based on the first document.
    current_year = "2012"
    
    for line in raw_lines:
        line = line.strip().strip('"')
        
        # 3. Check if the line sets a new year
        if "START" in line:
            year_match = year_pattern.search(line)
            if year_match:
                current_year = year_match.group(1) # Update the tracking variable!
            continue # We skip this line so it doesn't get processed as a person
            
        # Skip empty lines and the eligibility markers
        if not line or "NO LONGER ELIGIBLE" in line or len(line) < 5:
            continue
            
        try:
            # Extract Date
            date_match = date_pattern.search(line)
            date = date_match.group(1) if date_match else "UNKNOWN"
            
            # Extract Amount
            amt_search = re.search(r'\$\!?\s*(\d+(?:\.\d{2})?|\d+)', line)
            amount = "0.00"
            middle = line
            
            if amt_search:
                amount = amt_search.group(1)
                middle = middle.replace(amt_search.group(0), '', 1)
            else:
                amt_search = re.search(r'[-–—]\s*(\d+\.\d{2}|\d+)\s*(?:[A-Za-z]|$)', line)
                if amt_search:
                    amount = amt_search.group(1)
                    middle = middle.replace(amt_search.group(1), '', 1)

            if date_match:
                middle = middle.replace(date_match.group(0), '', 1)
                
            middle = middle.replace('$', '').strip(' ,.!-–—')
            
            # Smart Split
            split_match = re.search(r'(\s+[-–—]\s+|\s*\b(?:2000-|2500-|GRU|Rent|Motel|GC|GHB|M|R)\b)', middle, re.IGNORECASE)
            
            if split_match:
                idx = split_match.start()
                name = middle[:idx]
                category = middle[idx:]
            else:
                name = middle
                category = "Uncategorized"
            
            # Clean up edges and stray parentheses
            name = name.replace('(', '').replace(')', '').strip(' ,-–—')
            category = category.replace('(', '').replace(')', '').strip(' ,-–—')
            
            # 4. THE MAGIC STEP: If the extracted date only has a month and day, append the tracked year
            if date != "UNKNOWN" and date.count('/') == 1:
                date = f"{date}/{current_year}"
            
            parsed_data.append({
                'Date': date,
                'Name': name,
                'Category': category,
                'Amount': amount,
                'Original_Line': line 
            })
            
        except Exception as e:
            error_log.append(f"Failed to parse: {line} | Error: {e}")
            
    return parsed_data, error_log

# Execute the workflow
if __name__ == "__main__":
    files_to_parse = [
        "COM HISTORIC RESTRICTED LIST 2012-2021.docx",
        "FUMC COMMUNITY OUTREACH MINISTRY.docx"
    ]
    
    all_raw_lines = []
    for file in files_to_parse:
        print(f"Extracting text from {file}...")
        try:
            all_raw_lines.extend(extract_text_from_docx(file))
        except Exception as e:
            print(f"Error reading {file}: {e}")

    print("Parsing data...")
    parsed_records, errors = parse_historic_data(all_raw_lines)
    
    csv_filename = 'parsed_budget.csv'
    with open(csv_filename, 'w', newline='', encoding='utf-8') as csvfile:
        fieldnames = ['Date', 'Name', 'Category', 'Amount', 'Original_Line']
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        
        writer.writeheader()
        for record in parsed_records:
            writer.writerow(record)
            
    print(f"Successfully saved {len(parsed_records)} records to {csv_filename} without stray parentheses!")
    
    # Keeps the window open on Windows if double-clicked
    input("\nPress Enter to exit...")