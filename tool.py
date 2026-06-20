import argparse

from coin_sync import sync_all

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="同步 allcoins.xlsx 与 coins.json")
    parser.add_argument("--no-auto-add", action="store_true", help="仅更新 merged_coins.xlsx，不写入 coins.json")
    args = parser.parse_args()

    result = sync_all(auto_add=not args.no_auto_add)
    merge = result["merge"]
    print(f"[OK] merged_coins.xlsx updated ({merge['output']})")
    print(f"     matched={merge['matched']}, excel_new={merge['missing_from_json']}, resolved={merge['resolved_in_excel']}")

    if result["auto_add"]:
        added = result["auto_add"]["added"]
        skipped = result["auto_add"]["skipped"]
        print(f"[OK] coins.json auto-added {len(added)} coins (total {result['auto_add']['total']})")
        if added:
            for c in added[:10]:
                print(f"   + {c['coin']} ({c['chain']}) {c['address'][:20]}...")
            if len(added) > 10:
                print(f"   ... 还有 {len(added) - 10} 个")
        if skipped:
            print(f"   跳过 {len(skipped)} 个（无合约或原生币）")
