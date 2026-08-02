import argparse
import sys
import os
import json
from agent.workflow import run_workflow_cycle, run_url_list_workflow, run_tech_workflow, run_excel_import

def print_header():
    print("=" * 65)
    print("                TRENDHUNTER: LOCAL AI AGENT ENGINE               ")
    print("=" * 65)

def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
        
    parser = argparse.ArgumentParser(description="TrendHunter: Autonomous Short-Form Video Trend Researcher & Downloader")
    parser.add_argument("-c", "--category", default=None,
                        help="The category/niche to research (e.g. AI, Cooking, Business, Tech)")
    parser.add_argument("-l", "--limit", type=int, default=None,
                        help="Target number of successfully downloaded videos (typically 5 to 8)")
    parser.add_argument("--urls", default=None,
                        help="Path to a text file containing video URLs (one per line) to download and analyze directly.")
    parser.add_argument("--excel", default=None,
                        help="Path to an Excel (.xlsx) file containing URLs in column A to import and download.")
    parser.add_argument("--mock-fallback", choices=["true", "false"], default=None,
                        help="Override settings to force or disable mock cache fallback for search platform tools")
    
    args = parser.parse_args()
    
    # Apply CLI override for mock search fallback if specified
    if args.mock_fallback is not None:
        os.environ["USE_MOCK_FALLBACK"] = args.mock_fallback
        print(f"[*] Overriding USE_MOCK_FALLBACK to: {args.mock_fallback}")

    category = args.category
    limit = args.limit
    urls_file = args.urls
    excel_file = args.excel

    # Interactive Agent Mode: Prompt user if no category, no urls, and no excel is supplied via CLI arguments
    if category is None and urls_file is None and excel_file is None:
        print_header()
        try:
            print("[?] Select mode:")
            print("  1. Search trends by Category (e.g., TikTok/Douyin/Facebook discovery)")
            print("  2. Process a list of specific URLs directly from a file")
            print("  3. Import video URLs from Excel (.xlsx)")
            mode = input("Choose mode (1, 2, or 3, default 1): ").strip()
            
            if mode == "2":
                urls_file = input("[?] Enter path to the URL text file (default urls.txt): ").strip()
                if not urls_file:
                    urls_file = "urls.txt"
            elif mode == "3":
                excel_file = input("[?] Enter path to the Excel file: ").strip()
            else:
                category = input("[?] Enter the video trend category you want to find (e.g., AI, Business, Cooking, Fashion, Tech): ").strip()
                if not category:
                    category = None
                    print("[*] No category provided. Using default general queries.")
                
                limit_input = input("[?] How many videos do you want to download? (5-8, default 5): ").strip()
                if limit_input:
                    try:
                        limit = int(limit_input)
                        if not (5 <= limit <= 8):
                            print("[!] Warning: Limit must be between 5 and 8. Defaulting to 5.")
                            limit = 5
                    except ValueError:
                        print("[!] Invalid number. Defaulting to 5.")
                        limit = 5
                else:
                    limit = 5
        except KeyboardInterrupt:
            print("\n[*] Exiting TrendHunter Agent.")
            sys.exit(0)
    else:
        # Validate CLI limit argument if provided
        if limit is not None:
            if not (5 <= limit <= 8):
                print(f"[!] Warning: Requested limit {limit} is outside 5-8 range. Defaulting to 5.")
                limit = 5
        else:
            limit = 5

    try:
        if excel_file is not None:
            print(f"\n[*] Starting Excel URL import workflow...")
            print(f"[*] Excel File Path: {excel_file}")
            print("=" * 65)
            summary = run_excel_import(excel_file)
            limit = summary.get("valid_unique_count", 0)
        elif urls_file is not None:
            print(f"\n[*] Starting URL list processing workflow...")
            print(f"[*] URL File Path: {urls_file}")
            print("=" * 65)
            summary = run_url_list_workflow(urls_file)
            limit = len(summary.get("downloaded_items", [])) + len(summary.get("errors_logged", []))
        elif category is not None and category.lower() in ["technology", "tech"]:
            print(f"\n[*] Starting AI-powered Technology trend workflow...")
            print(f"[*] Target Download Count: {limit}")
            print("=" * 65)
            summary = run_tech_workflow(target_downloads=limit)
        else:
            print(f"\n[*] Starting TrendHunter local agent cycle...")
            print(f"[*] Research Category: {category if category else 'Default Settings'}")
            print(f"[*] Target Download Count: {limit}")
            print("=" * 65)
            summary = run_workflow_cycle(category=category, target_downloads=limit)
        
        print("\n==================================================")
        print("                 EXECUTION REPORT                 ")
        print("==================================================")
        print(f"Status:             {summary['execution_status']}")
        print(f"Discovered:         {summary.get('total_discovered', 0)}")
        print(f"Unique Candidates:  {summary.get('unique_candidates', 0)}")
        print(f"Downloaded & STT:   {summary['downloaded_count']} / {limit} (Processed)")
        print(f"Errors Logged:      {len(summary['errors_logged'])}")
        print("==================================================")
        
        if summary['downloaded_count'] > 0:
            print("\nProcessed Items:")
            for idx, item in enumerate(summary['downloaded_items'], 1):
                url_val = item.get('url') or item.get('source_url') or "N/A"
                print(f" {idx}. [{item.get('category', 'N/A')}] {url_val} (Score: {item.get('score', 0.0)})")
                print(f"    Local Path: {item['local_path']}")
                if item.get('hook_analysis'):
                    print(f"    Visual Hook: {item['hook_analysis'][:70]}...")
                elif item.get('summary'):
                    print(f"    AI Summary: {item['summary'][:70]}...")
                print("-" * 50)
                
        if summary['errors_logged']:
            print("\nErrors Logged:")
            for err in summary['errors_logged']:
                print(f" - [{err.get('platform', 'GENERAL').upper()}]: {err['error_message']}")
        
        print("\n[JSON OUTPUT SPECIFICATION]")
        print(json.dumps(summary, indent=2))
        
    except Exception as e:
        print(f"\n[CRITICAL ERROR] Workflow failed: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
