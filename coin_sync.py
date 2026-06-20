"""从 allcoins.xlsx 同步币种列表，并通过 CoinGecko 自动补全新币合约地址。"""

import json
import os
import re
import time
from collections import defaultdict

import pandas as pd
import requests

COINS_JSON = "coins.json"
EXCEL_PATH = "allcoins.xlsx"
MERGED_PATH = "merged_coins.xlsx"
CG_CACHE = "coingecko_cache.json"
CG_CACHE_TTL = 24 * 3600

NATIVE_SKIP = {
    "BTC", "ETH", "BCH", "XRP", "LTC", "TRX", "ETC", "XLM", "ADA", "XMR",
    "DASH", "ZEC", "XTZ", "BNB", "SOL", "DOT", "AVAX", "ATOM", "NEAR",
    "FIL", "ICP", "APT", "SUI", "SEI", "TIA", "KAS", "INJ", "STX", "HBAR",
    "ALGO", "EGLD", "FLOW", "MINA", "ROSE", "CELO", "ONE", "IOTA", "VET",
    "NEO", "QTUM", "THETA", "ZIL", "KSM", "ICX", "XEM", "BSV", "LINK",
    "UNI", "AAVE", "MKR", "COMP", "SNX", "CRV", "YFI", "SUSHI",
}

CHAIN_PLATFORMS = [
    ("ETH", "ethereum", 1),
    ("BSC", "binance-smart-chain", 56),
]


def normalize_symbol(coin_name):
    name = str(coin_name).strip()
    m = re.match(r"^(1000000|1000|1M)(.+)$", name, re.I)
    if m:
        return m.group(2).upper()
    if name.upper().startswith("1MBABYDOGE"):
        return "BABYDOGE"
    return name.upper()


def safe_write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_coins(path=COINS_JSON):
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_excel_coins(path=EXCEL_PATH):
    df = pd.read_excel(path, header=None)
    return [str(x).strip() for x in df.iloc[:, 1].tolist() if str(x).strip()]


def fetch_coingecko_map(force=False):
    if not force and os.path.exists(CG_CACHE):
        age = time.time() - os.path.getmtime(CG_CACHE)
        if age < CG_CACHE_TTL:
            with open(CG_CACHE, "r", encoding="utf-8") as f:
                cached = json.load(f)
            return cached["map"]

    resp = requests.get(
        "https://api.coingecko.com/api/v3/coins/list?include_platform=true",
        timeout=60,
    )
    resp.raise_for_status()
    sym_map = defaultdict(list)
    for item in resp.json():
        sym_map[item["symbol"].upper()].append(item)

    serializable = {k: v for k, v in sym_map.items()}
    safe_write_json(CG_CACHE, {"map": serializable, "fetched_at": time.time()})
    return serializable


def lookup_eth_bsc(coin_name, sym_map):
    base = normalize_symbol(coin_name)
    matches = sym_map.get(base, [])
    eth_addr = bsc_addr = None
    for m in matches:
        platforms = m.get("platforms") or {}
        if platforms.get("ethereum") and not eth_addr:
            eth_addr = platforms["ethereum"]
        if platforms.get("binance-smart-chain") and not bsc_addr:
            bsc_addr = platforms["binance-smart-chain"]
    return eth_addr, bsc_addr


def pick_chain(eth_addr, bsc_addr):
    if eth_addr:
        return "ETH", eth_addr, 1
    if bsc_addr:
        return "BSC", bsc_addr, 56
    return None, None, None


def merge_coins_table(excel_path=EXCEL_PATH, json_path=COINS_JSON, output_path=MERGED_PATH):
    coins_from_excel = load_excel_coins(excel_path)
    data = load_coins(json_path)
    df_json = pd.DataFrame(data) if data else pd.DataFrame(columns=["coin", "chain", "address", "chainid"])

    if df_json.empty:
        df_both = df_json.copy()
        json_lower = set()
    else:
        df_json["coin_lower"] = df_json["coin"].str.lower()
        json_lower = set(df_json["coin_lower"])
        coins_lower = [c.lower() for c in coins_from_excel]
        df_both = df_json[df_json["coin_lower"].isin(coins_lower)].copy()
        df_both = df_both.drop(columns=["coin_lower"])

    coins_only_excel = [c for c in coins_from_excel if c.lower() not in json_lower]
    df_only_excel = pd.DataFrame({"coin": coins_only_excel})

    sym_map = fetch_coingecko_map()
    resolved = []
    for coin in coins_only_excel:
        eth, bsc = lookup_eth_bsc(coin, sym_map)
        chain, addr, chainid = pick_chain(eth, bsc)
        resolved.append({"coin": coin, "chain": chain, "address": addr, "chainid": chainid})
    df_resolved = pd.DataFrame(resolved)

    result = pd.concat([df_both, df_resolved], ignore_index=True)
    result.to_excel(output_path, index=False)

    matched = len(df_both)
    missing = len(coins_only_excel)
    resolved_count = df_resolved["address"].notna().sum()
    return {
        "matched": matched,
        "missing_from_json": missing,
        "resolved_in_excel": int(resolved_count),
        "output": output_path,
    }


def auto_add_new_coins(excel_path=EXCEL_PATH, json_path=COINS_JSON):
    coins_from_excel = load_excel_coins(excel_path)
    coins = load_coins(json_path)
    existing_names = {c["coin"].lower() for c in coins}
    existing_addrs = {c["address"].lower() for c in coins if c.get("address")}

    sym_map = fetch_coingecko_map()
    added, skipped = [], []

    for coin in coins_from_excel:
        if coin.lower() in existing_names:
            continue
        if coin.upper() in NATIVE_SKIP:
            skipped.append({"coin": coin, "reason": "native L1 跳过"})
            continue

        eth, bsc = lookup_eth_bsc(coin, sym_map)
        chain, addr, chainid = pick_chain(eth, bsc)
        if not addr:
            skipped.append({"coin": coin, "reason": "未找到 ETH/BSC 合约"})
            continue
        if addr.lower() in existing_addrs:
            skipped.append({"coin": coin, "reason": "地址已存在"})
            continue

        entry = {"coin": coin, "chain": chain, "address": addr, "chainid": chainid}
        coins.append(entry)
        existing_names.add(coin.lower())
        existing_addrs.add(addr.lower())
        added.append(entry)

    if added:
        safe_write_json(json_path, coins)

    return {"added": added, "skipped": skipped, "total": len(coins)}


def sync_all(auto_add=True, excel_path=EXCEL_PATH, json_path=COINS_JSON, output_path=MERGED_PATH):
    merge_result = merge_coins_table(excel_path, json_path, output_path)
    add_result = None
    if auto_add:
        add_result = auto_add_new_coins(excel_path, json_path)
        merge_result = merge_coins_table(excel_path, json_path, output_path)
    return {"merge": merge_result, "auto_add": add_result}
