import os
import sqlite3

# Connect to SQLite database (or create it if it doesn't exist)
conn = sqlite3.connect(f'parliament.db')
cursor = conn.cursor()


# Iterate over files in the directory one level down
for root, dirs, files in os.walk('/Users/dewoller/.config/fabric/patterns/'):
    print(root)
    for file in files:
        print(file)
        if file == 'system.md':
            file_path = os.path.join(root, file)
            # Read content of the text file
            with open(file_path, 'r', encoding='utf-8') as file:
                content = file.read()

            # Insert data into the table
            cursor.execute("INSERT INTO patterns (pattern_name, content) VALUES (?, ?)", (root, content))

# Commit the changes and close the connection
conn.commit()
conn.close()