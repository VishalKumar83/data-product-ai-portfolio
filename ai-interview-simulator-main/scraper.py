import os
from dotenv import load_dotenv

# Firecrawl SDK v2+ uses `Firecrawl` with `.scrape()`.
# Older SDK versions (v1) only have `FirecrawlApp` with `.scrape_url()`.
try:
    from firecrawl import Firecrawl
    USING_V2 = True
except ImportError:
    from firecrawl import FirecrawlApp as Firecrawl
    USING_V2 = False

# Explicitly load the .env file from the current directory
load_dotenv()

# Debug: Let's see if Python can read your key
api_key = os.getenv("FIRECRAWL_API_KEY")
print(f"Debug: API Key found in environment: {api_key is not None}")
print(f"Debug: Using Firecrawl SDK {'v2+' if USING_V2 else 'v1 (legacy)'}")

if not api_key:
    raise ValueError(
        "Could not read FIRECRAWL_API_KEY from the .env file. "
        "Please verify that the .env file is saved in the same folder as this script."
    )

# Pass the API key explicitly to the Firecrawl client
app = Firecrawl(api_key=api_key)

def scrape_interview_data(url: str):
    """
    Takes a URL (like a Reddit thread or blog post), scrapes it, and returns clean Markdown text.
    """
    print(f"Scraping data from: {url}...")
    try:
        # Scrape the URL (method name depends on SDK version)
        if USING_V2:
            scraped_data = app.scrape(url, formats=["markdown"])
        else:
            scraped_data = app.scrape_url(url)

        # Safely extract markdown whether it is a dictionary or a Document object
        if isinstance(scraped_data, dict):
            markdown = scraped_data.get("markdown")
        else:
            markdown = getattr(scraped_data, "markdown", None)

        if not markdown:
            print("Scrape returned no markdown content.")
            return None

        print(f"Scrape successful! ({len(markdown)} characters)")
        return markdown

    except Exception as e:
        print(f"Failed to scrape. Error: {e}")
        return None

if __name__ == "__main__":
    # Using the Levels.fyi link that is friendly to scraping
    test_url = "https://www.levels.fyi/blog/amazon-leadership-principles.html"
    print("Starting test run...")
    result = scrape_interview_data(test_url)

    if result:
        print("\n--- Snippet of Extracted Text ---\n")
        print(result[:800])