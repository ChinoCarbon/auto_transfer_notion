import json
import os
import time
import requests
import datetime
import statistics
import argparse
import random
import traceback
from concurrent.futures import ThreadPoolExecutor
from bisect import bisect_left, bisect_right, insort

# ----------------- 配置 -----------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
COINS_JSON = os.path.join(BASE_DIR, "coins.json")
JYS_JSON = os.path.join(BASE_DIR, "jys.json")
API_KEY_JSON = os.path.join(BASE_DIR, "api_key.json")
ALERTS_JSON = os.path.join(BASE_DIR, "logs", "alerts.json")
ALERT_DEBUG_LOG = os.path.join(BASE_DIR, "logs", "alert_debug.log")
DAILY_REQUEST_LIMIT = 100_000

TG_BOT_TOKEN = "7601987989:AAGd44OSyjEWlJYYMV5jT9UZcqgbHqy5SAo"
TG_CHAT_ID = "-4900974202"

SHORT_WINDOW_SEC = 15 * 60
LONG_WINDOW_SEC = 6 * 3600
SIGMA_THRESHOLD = 3.0
MIN_SHORT_SUM = 10
MIN_REQUEST_SEP = 0.25

CHAIN_OFFSET = {1: 1800, 56: 7200}
# ---------------------------------------

parser = argparse.ArgumentParser(description="多链合约交易监控（v9 稳定容错）")
parser.add_argument("--verbose", action="store_true", help="打印所有信息")
parser.add_argument("--debug-bsc", action="store_true", help="输出 BSC 调试信息")
args = parser.parse_args()
VERBOSE = args.verbose
DEBUG_BSC = args.debug_bsc


# ---------- 日志 ----------
def log_info(msg):
    if VERBOSE:
        print(f"[INFO] {msg}", flush=True)


def log_alert(msg):
    print(f"[ALERT] {msg}", flush=True)


def log_alert_file(msg):
    """警报文件读写专用日志，始终输出并追加到 logs/alert_debug.log"""
    line = f"[{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(f"[ALERT-LOG] {msg}", flush=True)
    try:
        os.makedirs(os.path.dirname(ALERT_DEBUG_LOG), exist_ok=True)
        with open(ALERT_DEBUG_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception as e:
        print(f"[ALERT-LOG] 写 debug 日志失败: {e}", flush=True)


def _file_stat(path):
    if not os.path.exists(path):
        return "不存在"
    return f"size={os.path.getsize(path)}B mtime={datetime.datetime.fromtimestamp(os.path.getmtime(path))}"


def safe_write_json(path, data):
    """安全写入 JSON 文件（先写 tmp 再原子替换）"""
    log_alert_file(f"safe_write_json 开始 path={path} items={len(data) if isinstance(data, list) else 'n/a'} cwd={os.getcwd()}")
    try:
        parent = os.path.dirname(path) or "."
        os.makedirs(parent, exist_ok=True)
        log_alert_file(f"safe_write_json 目录就绪 parent={parent} writable={os.access(parent, os.W_OK)}")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        tmp_size = os.path.getsize(tmp)
        os.replace(tmp, path)
        final_size = os.path.getsize(path) if os.path.exists(path) else -1
        log_alert_file(f"safe_write_json 完成 path={path} tmp_size={tmp_size} final_size={final_size} stat={_file_stat(path)}")
        if final_size <= 2:
            log_alert_file(f"safe_write_json 警告: 写入后文件过小 final_size={final_size}")
    except Exception as e:
        log_alert_file(f"safe_write_json 失败 path={path} err={e}\n{traceback.format_exc()}")
        raise


def ensure_alerts_file():
    """首次运行时自动创建 logs/alerts.json"""
    os.makedirs(os.path.dirname(ALERTS_JSON), exist_ok=True)
    if not os.path.exists(ALERTS_JSON):
        safe_write_json(ALERTS_JSON, [])
        log_alert_file(f"ensure_alerts_file 新建 {ALERTS_JSON}")
    elif os.path.getsize(ALERTS_JSON) == 0:
        safe_write_json(ALERTS_JSON, [])
        log_alert_file(f"ensure_alerts_file 空文件已修复 {ALERTS_JSON}")


def read_alerts(repair=True):
    """读取警报列表；文件为空或损坏时可选自动修复为 []"""
    ensure_alerts_file()
    try:
        with open(ALERTS_JSON, "r", encoding="utf-8") as f:
            content = f.read().strip()
        if not content:
            log_alert_file(f"read_alerts 文件为空 path={ALERTS_JSON} repair={repair}")
            if repair:
                safe_write_json(ALERTS_JSON, [])
            return []
        data = json.loads(content)
        if not isinstance(data, list):
            raise json.JSONDecodeError("alerts.json 根节点不是数组", content, 0)
        return data
    except (json.JSONDecodeError, OSError) as e:
        log_alert_file(f"read_alerts 无效，重置 repair={repair} err={e} stat={_file_stat(ALERTS_JSON)}")
        if repair:
            safe_write_json(ALERTS_JSON, [])
        return []


def append_alert(entry):
    """追加一条警报记录"""
    log_alert_file(f"append_alert 开始 coin={entry.get('coin')} chain={entry.get('chain')} path={ALERTS_JSON}")
    try:
        logs = read_alerts(repair=True)
        log_alert_file(f"append_alert 读取现有 {len(logs)} 条")
        logs.append(entry)
        safe_write_json(ALERTS_JSON, logs[-200:])
        verify = read_alerts(repair=False)
        log_alert_file(f"append_alert 完成 写入后共 {len(verify)} 条 stat={_file_stat(ALERTS_JSON)}")
        if len(verify) == 0:
            log_alert_file("append_alert 警告: 写入后验证仍为空!")
    except Exception as e:
        log_alert_file(f"append_alert 失败 err={e}\n{traceback.format_exc()}")
        raise


# ---------- Telegram 异步 ----------
executor = ThreadPoolExecutor(max_workers=4)
def send_telegram_message_async(text):
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        return
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    def _send():
        try:
            requests.post(url, data={
                "chat_id": TG_CHAT_ID,
                "text": text,
                "parse_mode": "HTML"
            }, timeout=10)
        except Exception as e:
            log_info(f"Telegram 推送失败: {e}")
    executor.submit(_send)


# ---------- 载入多个API Key ----------
def load_api_keys(file_path=API_KEY_JSON):
    with open(file_path, "r", encoding="utf-8") as f:
        keys = json.load(f)
    if not isinstance(keys, list) or not keys:
        raise ValueError("api_key.json 格式错误或为空")
    return keys

api_keys = load_api_keys()
api_index = 0
def get_next_api_key():
    global api_index
    key = api_keys[api_index % len(api_keys)]
    api_index += 1
    if VERBOSE:
        log_info(f"[API_KEY] 使用第 {api_index % len(api_keys)} 个 key ({key[:4]}...{key[-4:]})")
    return key


# ---------- 网络请求 ----------
def safe_request(url, params, retries=2, timeout=15):
    for attempt in range(retries + 1):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            r.raise_for_status()
            data = r.json()
            # 检查是否被限流
            if isinstance(data.get("result"), str) and "Free API access" in data["result"]:
                log_info("⚠️ API 被限流，暂时跳过该请求。")
                return None
            return data
        except requests.exceptions.RequestException as e:
            log_info(f"⚠️ 网络错误: {e} (重试 {attempt + 1}/{retries})")
            time.sleep(3 + random.random() * 2)
    return None


# ---------- 工具 ----------
def get_latest_block_v2(chainid=1):
    """安全地获取最新区块号"""
    url = "https://api.etherscan.io/v2/api"
    params = {
        "chainid": chainid,
        "module": "proxy",
        "action": "eth_blockNumber",
        "apikey": get_next_api_key()
    }
    data = safe_request(url, params)
    if not data or "result" not in data:
        log_info(f"[WARN] 无法获取 chain={chainid} 最新区块（响应为空）")
        return None

    result = str(data["result"])
    if not result.startswith("0x"):
        log_info(f"[WARN] API 被限流或返回错误文本：{result[:60]}...")
        return None

    try:
        return int(result, 16)
    except Exception as e:
        log_info(f"[WARN] 区块号解析失败 ({result}): {e}")
        return None


def fetch_transactions_v2(address, start_block, end_block, chainid=1):
    """v2 API 获取交易记录"""
    url = "https://api.etherscan.io/v2/api"
    params = {
        "chainid": chainid,
        "module": "account",
        "action": "txlist",
        "address": address,
        "startblock": start_block,
        "endblock": end_block,
        "sort": "asc",
        "apikey": get_next_api_key()
    }
    resp = safe_request(url, params)
    if not resp or resp.get("status") != "1":
        return []
    return resp.get("result", [])


# ---------- 数据加载 ----------
def load_coins():
    with open(COINS_JSON, "r", encoding="utf-8") as f:
        coins = json.load(f)
    return [c for c in coins if c.get("chain", "").upper() in ("ETH", "BSC")]


def load_exchange_addresses():
    try:
        with open(JYS_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {d["address"].lower() for d in data}
    except Exception as e:
        log_info(f"⚠️ 读取交易所地址失败: {e}")
        return set()


# ---------- 检测 ----------
def detect_by_single_tx(timestamps, t_now):
    left_short = t_now - SHORT_WINDOW_SEC
    r = bisect_right(timestamps, t_now)
    l = bisect_left(timestamps, left_short)
    short_count = r - l
    if short_count < MIN_SHORT_SUM:
        return False, short_count, None, None, None

    num_bins = max(1, LONG_WINDOW_SEC // SHORT_WINDOW_SEC)
    start_long = t_now - LONG_WINDOW_SEC
    long_counts = []
    for b in range(num_bins):
        b_start = start_long + b * SHORT_WINDOW_SEC
        b_end = b_start + SHORT_WINDOW_SEC
        c_l = bisect_left(timestamps, b_start)
        c_r = bisect_left(timestamps, b_end)
        long_counts.append(c_r - c_l)

    mu = statistics.mean(long_counts)
    sigma = statistics.pstdev(long_counts)
    is_peak = short_count > mu + SIGMA_THRESHOLD * sigma
    is_trend = (short_count > mu * 1.5 and short_count - mu > 5)

    if is_peak:
        return True, short_count, mu, sigma, "🚨 瞬时尖峰"
    elif is_trend:
        return True, short_count, mu, sigma, "📈 长期高频"
    else:
        return False, short_count, mu, sigma, None


def merge_poll_alerts(detections):
    if not detections:
        return []
    alarms, ongoing = [], None
    for t_now, sc, mu, sigma, typ in detections:
        if ongoing is None:
            ongoing = {"start_ts": t_now, "end_ts": t_now, "max_sc": sc, "mu": mu, "sigma": sigma, "type": typ}
        else:
            if t_now - ongoing["end_ts"] <= SHORT_WINDOW_SEC:
                ongoing["end_ts"] = t_now
                ongoing["max_sc"] = max(ongoing["max_sc"], sc)
            else:
                alarms.append(ongoing)
                ongoing = {"start_ts": t_now, "end_ts": t_now, "max_sc": sc, "mu": mu, "sigma": sigma, "type": typ}
    if ongoing:
        alarms.append(ongoing)
    return alarms


def pretty_print_alarm(coin_name, address, alarm, chainid):
    """打印并记录报警，同时异步推送 Telegram"""
    try:
        tz = datetime.timezone(datetime.timedelta(hours=8))
        start = datetime.datetime.fromtimestamp(alarm["start_ts"], tz)
        end = datetime.datetime.fromtimestamp(alarm["end_ts"], tz)
        max_sc = alarm.get("max_sc", 0)
        mu = round(alarm.get("mu", 0), 2)
        sigma = round(alarm.get("sigma", 0), 2)
        typ = alarm.get("type", "未知")

        log_alert(
            f"[{chainid}][{coin_name}] {start} ~ {end} "
            f"类型={typ} 峰值={max_sc} 均值={mu} σ={sigma}"
        )

        msg = (
            f"📢 <b>{coin_name}</b> ({chainid})\n"
            f"<b>类型：</b>{typ}\n"
            f"<b>时间：</b>{start} ~ {end}\n"
            f"<b>峰值：</b>{max_sc}\n"
            f"<b>均值：</b>{mu}  σ={sigma}\n"
            f"<b>地址：</b><code>{address}</code>"
        )
        send_telegram_message_async(msg)

        data = {
            "chain": str(chainid),
            "coin": coin_name,
            "type": typ,
            "start": str(start),
            "end": str(end),
            "volume": max_sc,
        }
        log_alert_file(f"pretty_print_alarm 准备写入 coin={coin_name} ALERTS_JSON={ALERTS_JSON}")
        append_alert(data)
        log_alert_file(f"pretty_print_alarm 写入流程结束 coin={coin_name}")

    except Exception as e:
        log_alert_file(f"pretty_print_alarm 异常 coin={coin_name} err={e}\n{traceback.format_exc()}")
        print(f"[ERROR] pretty_print_alarm 异常: {e}", flush=True)


# ---------- 主循环 ----------
def main_loop():
    coins = load_coins()
    if not coins:
        print("❌ coins.json 中没有 ETH/BSC 币，退出。")
        return

    jys_addresses = load_exchange_addresses()
    log_info(f"已加载 {len(jys_addresses)} 个交易所地址。")

    num_coins = len(coins)
    per_min = max(1, int(1440 * num_coins / DAILY_REQUEST_LIMIT))
    print(f"检测到 {num_coins} 个合约，轮询间隔 {per_min} 分钟。")

    active_chains = {c.get("chainid", 1) for c in coins}
    latest_blocks = {}
    for cid in active_chains:
        block = get_latest_block_v2(cid)
        if block is None:
            log_info(f"[WARN] chain={cid} 获取最新区块失败，3 秒后重试...")
            time.sleep(3)
            block = get_latest_block_v2(cid)
        latest_blocks[cid] = block
    now = time.monotonic()
    states = {}

    for c in coins:
        cid = c.get("chainid", 1)
        latest_block = latest_blocks.get(cid) or 0
        offset = CHAIN_OFFSET.get(cid, 2000)
        start_block = max(0, latest_block - offset)
        states[c["address"].lower()] = {
            "coin": c["coin"],
            "chain": c.get("chain", "ETH").upper(),
            "address": c["address"].lower(),
            "chainid": cid,
            "last_block": start_block,
            "last_polled": now - per_min * 60,
            "timestamps": [],
            "interval_sec": per_min * 60
        }

    last_request_time = 0
    last_coins_reload = time.monotonic()
    COINS_RELOAD_INTERVAL = 300
    print("进入轮询主循环...")
    while True:
        try:
            if time.monotonic() - last_coins_reload >= COINS_RELOAD_INTERVAL:
                last_coins_reload = time.monotonic()
                fresh = load_coins()
                for c in fresh:
                    addr = c["address"].lower()
                    if addr not in states:
                        cid = c.get("chainid", 1)
                        latest_block = latest_blocks.get(cid) or get_latest_block_v2(cid) or 0
                        offset = CHAIN_OFFSET.get(cid, 2000)
                        start_block = max(0, latest_block - offset)
                        states[addr] = {
                            "coin": c["coin"],
                            "chain": c.get("chain", "ETH").upper(),
                            "address": addr,
                            "chainid": cid,
                            "last_block": start_block,
                            "last_polled": time.monotonic() - per_min * 60,
                            "timestamps": [],
                            "interval_sec": per_min * 60,
                        }
                        active_chains.add(cid)
                        log_info(f"[INFO] 热加载新币 {c['coin']} ({c.get('chain')})")

            latest_blocks = {cid: get_latest_block_v2(cid) for cid in active_chains}

            for s in states.values():
                if time.monotonic() - s["last_polled"] < s["interval_sec"]:
                    continue
                if time.monotonic() - last_request_time < MIN_REQUEST_SEP:
                    time.sleep(MIN_REQUEST_SEP)

                addr, coin_name, chain, chainid = s["address"], s["coin"], s["chain"], s["chainid"]
                start_block = s["last_block"]
                latest_block = latest_blocks.get(chainid)
                s["last_polled"] = time.monotonic()

                if not latest_block or latest_block <= start_block:
                    log_info(f"[{chain}][{coin_name}] 无新块 (last_block={start_block})")
                    continue

                txs = fetch_transactions_v2(addr, start_block, latest_block, chainid)
                last_request_time = time.monotonic()
                s["last_block"] = latest_block

                if not txs:
                    log_info(f"[{chain}][{coin_name}] 拉取失败或无交易 (blocks {start_block}~{latest_block})")
                    continue

                filtered = []
                for tx in txs:
                    frm, to = tx.get("from", "").lower(), tx.get("to", "").lower()
                    if frm in jys_addresses:
                        t = int(tx.get("timeStamp", "0"))
                        if t > 1e12:
                            t //= 1000
                        filtered.append(t)

                if not filtered:
                    log_info(f"[{chain}][{coin_name}] 无交易所相关交易")
                    continue

                detections = []
                for t in filtered:
                    insort(s["timestamps"], t)
                    cutoff = t - LONG_WINDOW_SEC
                    while s["timestamps"] and s["timestamps"][0] < cutoff:
                        s["timestamps"].pop(0)
                    is_abn, sc, mu, sigma, typ = detect_by_single_tx(s["timestamps"], t)
                    if is_abn:
                        detections.append((t, sc, mu, sigma, typ))

                if detections:
                    alarms = merge_poll_alerts(detections)
                    for a in alarms:
                        pretty_print_alarm(coin_name, addr, a, chain)
                else:
                    log_info(f"[{chain}][{coin_name}] 无警报 (blocks {start_block}~{latest_block})")

            time.sleep(0.3)
        except Exception as e:
            log_info(f"[ERROR] 主循环异常: {e}")
            time.sleep(3)


# ==============================================
# 动态管理币种与交易所
# ==============================================
def add_coin(coin, address, chain="ETH", chainid=1):
    """动态添加币种"""
    if not coin or not address:
        log_info("[WARN] 添加币失败：coin或address为空")
        return False
    try:
        if os.path.exists(COINS_JSON):
            with open(COINS_JSON, "r", encoding="utf-8") as f:
                coins = json.load(f)
        else:
            coins = []

        for c in coins:
            if c["address"].lower() == address.lower():
                log_info(f"[INFO] 币 {coin} 已存在，跳过添加")
                return True

        new_entry = {
            "coin": coin,
            "address": address,
            "chain": chain.upper(),
            "chainid": chainid
        }
        coins.append(new_entry)
        safe_write_json(COINS_JSON, coins)
        log_info(f"[INFO] 动态加入币 {coin} ({chain}:{address})")
        return True
    except Exception as e:
        log_info(f"[ERROR] add_coin 异常: {e}")
        return False


def remove_coin(address):
    """删除币种"""
    try:
        if not os.path.exists(COINS_JSON):
            return False
        with open(COINS_JSON, "r", encoding="utf-8") as f:
            coins = json.load(f)
        new_list = [c for c in coins if c["address"].lower() != address.lower()]
        safe_write_json(COINS_JSON, new_list)
        log_info(f"[INFO] 已移除币地址 {address}")
        return True
    except Exception as e:
        log_info(f"[ERROR] remove_coin 异常: {e}")
        return False


def add_exchange(label, address):
    """添加交易所地址"""
    if not label or not address:
        log_info("[WARN] 添加交易所失败：label或address为空")
        return False
    try:
        if os.path.exists(JYS_JSON):
            with open(JYS_JSON, "r", encoding="utf-8") as f:
                jys = json.load(f)
        else:
            jys = []

        for j in jys:
            if j["address"].lower() == address.lower():
                log_info(f"[INFO] 交易所 {label} 已存在，跳过添加")
                return True

        jys.append({"label": label, "address": address})
        safe_write_json(JYS_JSON, jys)
        log_info(f"[INFO] 动态加入交易所 {label} ({address})")
        return True
    except Exception as e:
        log_info(f"[ERROR] add_exchange 异常: {e}")
        return False


def remove_exchange(address):
    """删除交易所"""
    try:
        if not os.path.exists(JYS_JSON):
            return False
        with open(JYS_JSON, "r", encoding="utf-8") as f:
            jys = json.load(f)
        new_list = [j for j in jys if j["address"].lower() != address.lower()]
        safe_write_json(JYS_JSON, new_list)
        log_info(f"[INFO] 已移除交易所地址 {address}")
        return True
    except Exception as e:
        log_info(f"[ERROR] remove_exchange 异常: {e}")
        return False


# ---------- 启动 ----------
if __name__ == "__main__":
    ensure_alerts_file()
    print("[START] multi-chain monitor v9")
    print(f"[START] cwd={os.getcwd()}")
    print(f"[START] BASE_DIR={BASE_DIR}")
    print(f"[START] alerts file: {ALERTS_JSON} ({_file_stat(ALERTS_JSON)})")
    print(f"[START] debug log:   {ALERT_DEBUG_LOG}")
    print(f"[START] coins file:  {COINS_JSON}")
    print("[TIP] tail -f logs/alert_debug.log  或  tail -f logs/app.log")
    main_loop()