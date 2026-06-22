from flask import Flask, jsonify, send_from_directory, request
import os, json
from monitor_worker import (
    add_coin, remove_coin, add_exchange, remove_exchange,
    ALERTS_JSON, ALERT_DEBUG_LOG, BASE_DIR,
    read_alerts, ensure_alerts_file, log_alert_file, _file_stat,
)
from coin_sync import sync_all

ensure_alerts_file()
log_alert_file(f"dashboard 启动 cwd={os.getcwd()} ALERTS_JSON={ALERTS_JSON} stat={_file_stat(ALERTS_JSON)}")

app = Flask(__name__, static_folder="static", static_url_path="/static")

# ========== 页面 ==========
@app.route("/")
def index():
    return send_from_directory("static", "index.html")

@app.route("/js/<path:filename>")
def serve_js(filename):
    return send_from_directory("static/js", filename)

# ========== 报警数据 ==========
@app.route("/alerts")
def alerts():
    data = read_alerts(repair=True)
    if len(data) == 0:
        log_alert_file(f"dashboard GET /alerts 返回空 path={ALERTS_JSON} stat={_file_stat(ALERTS_JSON)} cwd={os.getcwd()}")
    return jsonify(data)

# ========== 币列表 ==========
@app.route("/coins", methods=["GET"])
def list_coins():
    """获取当前监控币种"""
    fpath = os.path.join(BASE_DIR, "coins.json")
    if not os.path.exists(fpath):
        return jsonify([])
    try:
        with open(fpath, "r", encoding="utf-8") as f:
            coins = json.load(f)
    except Exception:
        coins = []
    return jsonify(coins)

@app.route("/coins", methods=["POST"])
def api_add_coin():
    """添加币种"""
    data = request.get_json(force=True)
    ok = add_coin(
        data.get("coin"),
        data.get("address"),
        data.get("chain", "ETH"),
        data.get("chainid", 1)
    )
    return jsonify({"success": ok})

@app.route("/coins", methods=["DELETE"])
def api_remove_coin():
    """删除币种"""
    data = request.get_json(force=True)
    ok = remove_coin(data.get("address"))
    return jsonify({"success": ok})

@app.route("/coins/sync", methods=["POST"])
def api_sync_coins():
    """从 allcoins.xlsx 同步并自动加入新币"""
    data = request.get_json(silent=True) or {}
    auto_add = data.get("auto_add", True)
    try:
        result = sync_all(auto_add=auto_add)
        add_info = result.get("auto_add") or {}
        return jsonify({
            "success": True,
            "merge": result["merge"],
            "added_count": len(add_info.get("added", [])),
            "added": add_info.get("added", []),
            "skipped_count": len(add_info.get("skipped", [])),
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

# ========== 交易所列表 ==========
@app.route("/exchanges", methods=["GET"])
def list_exchanges():
    """获取当前交易所列表"""
    fpath = os.path.join(BASE_DIR, "jys.json")
    if not os.path.exists(fpath):
        return jsonify([])
    try:
        with open(fpath, "r", encoding="utf-8") as f:
            exchanges = json.load(f)
    except Exception:
        exchanges = []
    return jsonify(exchanges)

@app.route("/exchanges", methods=["POST"])
def api_add_exchange():
    """添加交易所"""
    data = request.get_json(force=True)
    ok = add_exchange(data.get("label"), data.get("address"))
    return jsonify({"success": ok})

@app.route("/exchanges", methods=["DELETE"])
def api_remove_exchange():
    """删除交易所"""
    data = request.get_json(force=True)
    ok = remove_exchange(data.get("address"))
    return jsonify({"success": ok})

# ========== 启动 ==========
if __name__ == "__main__":
    print("Dashboard running at http://localhost:5001")
    app.run(host="0.0.0.0", port=5001, debug=True)
