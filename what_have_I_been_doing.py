import sqlite3
from datetime import datetime, timedelta
import subprocess
import llm
model = llm.get_model("qwen2.5:7b")

# Function to execute the SQL query and return results
def run_sql_query(db_path, target_time):

    
    sql = f"""WITH closest_timestamp AS (
        SELECT
        strftime('%Y-%m-%d %H:%M', f.timestamp )  as timestamp
        FROM
            frames f
        WHERE
            datetime( f.timestamp) > datetime( '{target_time}', '-5 minutes')
            AND datetime( f.timestamp) < datetime( '{target_time}', '5 minutes')
        ORDER BY
            ABS(datetime( f.timestamp) - datetime('{target_time}')) ASC
        LIMIT 1
    )
    SELECT
        ft.text
    FROM
        frames f
    JOIN
        frames_text ft ON f.id = ft.frameId
    WHERE
        strftime('%Y-%m-%d %H:%M', f.timestamp ) IN (SELECT timestamp FROM closest_timestamp); 
    """ 
    
    sql = f"""
    SELECT
        ft.text
    FROM
        frames f
    JOIN
        frames_text ft ON f.id = ft.frameId
    WHERE
        datetime( f.timestamp) > datetime( '{target_time}', '-3 minutes')
            AND datetime( f.timestamp) < datetime( '{target_time}', '3 minutes')
    """ 
    print(sql)

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute(sql)
    results = cursor.fetchall()
    conn.close()
    return [row[0] for row in results]

# Function to process the output using an LLM
def process_with_llm(words):
    print(words)
    # Optional, you can configure the key in other ways:
    response = model.prompt(prompt=words, system = 'here are the words from the screen. what is this person working on; what is the type of project, job description, and direcctory if you can discern.  Be brief'
                            )
    return(response.text())

# Main function to run the script for every 5-minute segment over the past 8 hours
def main():
    # Calculate the start time (8 hours ago from now)
    start_time = datetime.now() - timedelta(hours=8)

    db_path = '/Users/dewoller/Library/Containers/today.jason.rem/Data/Library/Application Support/today.jason.rem/db.sqlite3'

    while start_time < datetime.now():

        start_str = start_time.strftime('%Y-%m-%d %H:%M')
        words = run_sql_query(db_path, start_str)


        # Process the output with the LLM
        result = process_with_llm(words)
        print(result)

        # Move to the next 5-minute segment
        start_time += timedelta(minutes=5)
        

if __name__ == "__main__":
    main()
