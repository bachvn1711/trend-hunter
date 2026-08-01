import argparse
import sys
import os
import json
from agent.workflow import run_workflow_cycle

def print_header():
    print("=" * 65)
    print("                TRENDHUNTER: LOCAL AI AGENT ENGINE               ")
    print("=" * 65)

def main():
    parser = argparse.ArgumentParser(description="TrendHunter: Autonomous Short-Form Video Trend Researcher & Downloader")
    parser.add_argument("-c", "--category", default=None,
                        help="The category/niche to research (e.g. AI, Cooking, Business, Tech)")
    parser.add_argument("-l", "--limit", type=int, default=None,
                        help="Target number of successfully downloaded videos (typically 5 to 8)")
    parser.add_argument("--mock-fallback", choices=["true", "false"], default=None,
                        help="Override settings to force or disable mock cache fallback for search platform tools")
    
    args = parser.parse_args()
    
    # Apply CLI override for mock search fallback if specified
    if args.mock_fallback is not None:
        os.environ["USE_MOCK_FALLBACK"] = args.mock_fallback
        print(f"[*] Overriding USE_MOCK_FALLBACK to: {args.mock_fallback}")

    category = args.category
    limit = args.limit

    # Interactive Agent Mode: Prompt user if no category is supplied via CLI arguments
    if category is None:
        print_header()
        try:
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

    print(f"\n[*] Starting TrendHunter local agent cycle...")
    print(f"[*] Research Category: {category if category else 'Default Settings'}")
    print(f"[*] Target Download Count: {limit}")
    print("=" * 65)
    
    try:
        summary = run_workflow_cycle(category=category, target_downloads=limit)
        
        print("\n==================================================")
        print("                 EXECUTION REPORT                 ")
        print("==================================================")
        print(f"Status:             {summary['execution_status']}")
        print(f"Discovered:         {summary['total_discovered']}")
        print(f"Unique Candidates:  {summary['unique_candidates']}")
        print(f"Downloaded & STT:   {summary['downloaded_count']} / {limit} (Target)")
        print(f"Errors Logged:      {len(summary['errors_logged'])}")
        print("==================================================")
        
        if summary['downloaded_count'] > 0:
            print("\nDownloaded Items:")
            for idx, item in enumerate(summary['downloaded_items'], 1):
                print(f" {idx}. [{item['category']}] {item['url']} (Score: {item['score']})")
                print(f"    Local Path: {item['local_path']}")
                print(f"    Visual Hook: {item['hook_analysis'][:70]}...")
                print("-" * 50)
                
        if summary['errors_logged']:
            print("\nErrors Logged:")
            for err in summary['errors_logged']:
                print(f" - [{err['platform'].upper()}]: {err['error_message']}")
        
        print("\n[JSON OUTPUT SPECIFICATION]")
        print(json.dumps(summary, indent=2))
        
    except Exception as e:
        print(f"\n[CRITICAL ERROR] Workflow cycle failed: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
