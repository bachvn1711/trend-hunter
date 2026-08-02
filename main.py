import sys
import json
from typing import Any, Dict
from agent.workflow import run_workflow_cycle, run_url_list_workflow, run_tech_workflow, run_excel_import
from agent.channel_download import (
    run_channel_download,
    print_channel_preview,
    select_channel_videos,
)
from tools.channel_discovery import discover_channel_videos, ChannelAccessError
from config.settings import DEFAULT_EXCEL_PATH, CHANNEL_MAX_VIDEOS


def print_header():
    print("=" * 65)
    print("                TRENDHUNTER: LOCAL AI AGENT ENGINE               ")
    print("=" * 65)
    print("                        DOWNLOAD MANAGER                         ")
    print("=" * 65)


def print_menu():
    print("\nChoose a download mode:")
    print("  1. AI Trending Video Download")
    print("  2. Download from Excel")
    print("  3. Channel Download")
    print("  0. Exit")


def print_report(summary: Dict[str, Any]) -> None:
    print("\n==================================================")
    print("                 EXECUTION REPORT                 ")
    print("==================================================")
    print(f"Mode:               {summary.get('mode', 'N/A')}")
    print(f"Status:             {summary.get('execution_status', summary.get('status', 'N/A'))}")
    print(f"Valid unique URLs:  {summary.get('valid_count', summary.get('valid_unique_count', 0))}")
    print(f"Downloaded:         {summary.get('downloaded_count', 0)}")
    print(f"Failed:             {summary.get('failed_count', summary.get('download_failed_count', 0))}")
    print(f"Skipped:            {len(summary.get('skipped_items', []))}")
    print("==================================================")

    if summary.get('downloaded_items'):
        print("\nDownloaded Items:")
        for idx, item in enumerate(summary['downloaded_items'], 1):
            url_val = item.get('url') or item.get('source_url') or item.get('canonical_url') or "N/A"
            print(f" {idx}. {url_val}")
            print(f"    Local Path: {item.get('local_path', 'N/A')}")
            print("-" * 50)

    if summary.get('errors_logged'):
        print("\nErrors Logged:")
        for err in summary['errors_logged']:
            print(f" - [{err.get('platform', 'GENERAL').upper()}]: {err.get('error_message', err)}")


def run_interactive_excel():
    excel_file = input(f"[?] Enter path to the Excel file (default: {DEFAULT_EXCEL_PATH}): ").strip()
    if not excel_file:
        excel_file = DEFAULT_EXCEL_PATH
    print(f"\n[*] Starting Excel import workflow...")
    print(f"[*] Excel File Path: {excel_file}")
    print("=" * 65)
    return run_excel_import(excel_file)


def run_interactive_channel():
    channel_url = input("\n[?] Enter a TikTok, Douyin, or Facebook channel URL: ").strip()
    if not channel_url:
        print("[!] No channel URL entered. Returning to menu.")
        return None

    try:
        discovery = discover_channel_videos(channel_url, max_videos=CHANNEL_MAX_VIDEOS)
    except ChannelAccessError as exc:
        print(f"[!] Channel access failed: {exc}")
        return None

    print_channel_preview(discovery)
    selected_count = select_channel_videos(discovery)
    if selected_count is None:
        print("[*] Download cancelled.")
        return None

    return run_channel_download(channel_url, selected_count=selected_count, videos=discovery.get("videos", []))


def run_interactive_ai():
    category = input("\n[?] Enter the video trend category you want to find (e.g., AI, Business, Cooking, Fashion, Tech): ").strip()
    if category.lower() in {"technology", "tech"}:
        print("\n[*] Starting AI-powered Technology trend workflow...")
        return run_tech_workflow()
    print(f"\n[*] Starting TrendHunter local agent cycle...")
    print(f"[*] Research Category: {category if category else 'Default Settings'}")
    return run_workflow_cycle(category=category or None)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    print_header()

    while True:
        print_menu()
        try:
            mode = input("Choose mode (1, 2, 3, or 0; default 1): ").strip()
        except KeyboardInterrupt:
            print("\n[*] Exiting TrendHunter Agent.")
            sys.exit(0)

        if mode == "2":
            summary = run_interactive_excel()
        elif mode == "3":
            summary = run_interactive_channel()
        elif mode == "0":
            print("\n[*] Exiting TrendHunter Agent.")
            sys.exit(0)
        else:
            summary = run_interactive_ai()

        if summary is None:
            continue

        print_report(summary)

        print("\n[JSON OUTPUT SPECIFICATION]")
        print(json.dumps(summary, indent=2))

        again = input("\n[*] Run another download? (y/N): ").strip().lower()
        if again not in {"y", "yes"}:
            print("[*] Exiting TrendHunter Agent.")
            sys.exit(0)


if __name__ == "__main__":
    main()
